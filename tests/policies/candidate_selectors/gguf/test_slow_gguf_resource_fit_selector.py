import json
import logging
from pathlib import Path
import os
import random
import subprocess
from typing import Dict, List, Optional
import uuid
import pytest
from tokenflash_runtime.detector import manufacturer_to_backend, ManufacturerEnum

from tokenflash.config.config import Config, set_global_config
from tokenflash.policies.resource_view import ResourceView
from tokenflash.third_party import executable
from tokenflash.worker.tools_manager import BUILTIN_GGUF_PARSER_VERSION
from tokenflash.logging import setup_logging
from tokenflash.policies.scorers.placement_scorer import PlacementScorer
from tokenflash.policies.candidate_selectors import GGUFResourceFitSelector

from tokenflash.scheduler.calculator import GPUOffloadEnum, _gguf_parser_command
from tokenflash.schemas.models import (
    GPUSelector,
    Model,
    PlacementStrategyEnum,
)
from tokenflash.schemas.workers import (
    GPUCoreInfo,
    MemoryInfo,
    SystemReserved,
    Worker,
    WorkerStatus,
)
from tests.fixtures.workers.fixtures import (
    linux_cpu_1,
    linux_cpu_2,
    linux_cpu_3,
    linux_nvidia_10_3090_24gx8,
    linux_nvidia_11_V100_32gx2,
    linux_nvidia_12_A40_48gx2,
    linux_nvidia_13_A100_80gx8,
    linux_nvidia_14_A100_40gx2,
    linux_nvidia_15_4080_16gx8,
    linux_nvidia_16_5000_16gx8,
    linux_nvidia_17_4090_24gx8,
    linux_nvidia_18_4090_24gx4_4080_16gx4,
    linux_nvidia_1_4090_24gx1,
    linux_nvidia_20_3080_12gx8,
    linux_nvidia_21_4090_24gx4_3060_12gx4,
    linux_nvidia_2_4080_16gx2,
    linux_nvidia_19_4090_24gx2,
    linux_nvidia_3_4090_24gx1,
    linux_nvidia_4_4080_16gx4,
    linux_nvidia_8_3090_24gx8,
    linux_nvidia_9_3090_24gx8,
    linux_rocm_1_7800_16gx1,
    macos_metal_1_m1pro_21g,
    macos_metal_2_m2_24g,
)

from unittest.mock import patch

from tests.utils.model import new_model

setup_logging(debug=True)


def assert_reference(case, workers, candidates, messages):
    """Check every ordered placement against rc1 with the bundled v0.32.0 parser.

    Captured offline from rc1 (6971e30d) using the same metadata, ResourceView
    and worker inputs. Each candidate indexes its primary placement followed by
    the subordinate placements. Identical device claims share a single entry.
    """
    path = Path(__file__).resolve().parents[3] / "fixtures" / "estimates"
    baseline = json.loads(
        (path / "placement-v0.32.0.json").read_text(encoding="utf-8")
    )[case]
    assert len(workers) == baseline["workers"]
    assert list(messages) == baseline["messages"]
    assert len(candidates) == len(baseline["candidates"])
    by_id = {w.id: w for w in workers}

    def check_device(expected, worker, node):
        claim = node.computed_resource_claim
        assert worker.id == expected["worker_id"]
        assert worker.name == expected["worker_name"]
        assert node.gpu_indexes == expected["gpu_indexes"]
        assert claim.is_unified_memory == expected["is_unified_memory"]
        assert claim.offload_layers == expected["offload_layers"]
        assert claim.total_layers == expected["total_layers"]
        assert claim.tensor_split == expected["tensor_split"]
        assert claim.ram == expected["ram"]
        assert 0 <= claim.ram <= worker.status.memory.total
        vram = expected["vram"]
        assert claim.vram == (
            None if vram is None else {int(k): v for k, v in vram.items()}
        )
        capacities = {
            gpu.index: gpu.memory.total for gpu in worker.status.gpu_devices or []
        }
        for index, value in (claim.vram or {}).items():
            assert index in node.gpu_indexes
            assert 0 <= value <= capacities[index]

    for candidate, indexes in zip(candidates, baseline["candidates"]):
        primary, *others = [baseline["placements"][i] for i in indexes]
        assert candidate.score == pytest.approx(primary["score"])
        check_device(primary, candidate.worker, candidate)
        subordinates = candidate.subordinate_workers or []
        assert len(subordinates) == len(others)
        for node, expected in zip(subordinates, others):
            worker = by_id[node.worker_id]
            assert node.worker_name == worker.name
            if node.worker_ip is not None:
                assert node.worker_ip == worker.ip
            check_device(expected, worker, node)


# The checked-in metadata follows the bundled parser v4 remote cache format.
# The shipped parser is the default. GGUF_PARSER_PATH can override it for testing.
def _parser_path() -> str:
    return os.getenv("GGUF_PARSER_PATH") or str(executable("gguf-parser"))


def check_parser(version: str = BUILTIN_GGUF_PARSER_VERSION) -> bool:
    parser_path = _parser_path()
    if not Path(parser_path).is_file():
        return False

    result = subprocess.run(
        [parser_path, "--version"], capture_output=True, text=True, check=True
    )
    parser_version = result.stdout.strip().split(" ")[-1]
    if parser_version != version:
        logging.error(
            f"Parser version mismatch: expected {version}, got {parser_version}"
        )
        return False

    return True


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_end_in_multi_worker_multi_gpu_partial_offload(
    config,
):
    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = [
        linux_nvidia_10_3090_24gx8(),
        linux_nvidia_11_V100_32gx2(),
        linux_nvidia_12_A40_48gx2(),
        linux_nvidia_13_A100_80gx8(),
        linux_nvidia_14_A100_40gx2(),
    ]

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768"],
    )

    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    instances = []
    resource_view = ResourceView(instances)
    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_bf16_end_in_multi_worker_multi_gpu_partial_offload",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_end_in_partial_offload(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = [
        linux_nvidia_2_4080_16gx2(),
        linux_nvidia_4_4080_16gx4(),
        linux_nvidia_19_4090_24gx2(),
        linux_nvidia_11_V100_32gx2(),
        linux_nvidia_12_A40_48gx2(),
        linux_nvidia_14_A100_40gx2(),
        linux_nvidia_15_4080_16gx8(),
        linux_nvidia_8_3090_24gx8(),
        linux_nvidia_9_3090_24gx8(),
        linux_nvidia_10_3090_24gx8(),
        macos_metal_2_m2_24g(),
        macos_metal_1_m1pro_21g(),
    ]

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768"],
        distributed_inference_across_workers=False,
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_bf16_end_in_partial_offload",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_end_in_cpu(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = [
        linux_nvidia_1_4090_24gx1(),
        linux_nvidia_2_4080_16gx2(),
        linux_nvidia_4_4080_16gx4(),
        linux_nvidia_3_4090_24gx1(),
        linux_nvidia_8_3090_24gx8(),
        linux_nvidia_9_3090_24gx8(),
        linux_nvidia_10_3090_24gx8(),
        linux_nvidia_15_4080_16gx8(),
        linux_nvidia_16_5000_16gx8(),
        linux_nvidia_17_4090_24gx8(),
        linux_nvidia_18_4090_24gx4_4080_16gx4(),
        linux_nvidia_19_4090_24gx2(),
        linux_nvidia_20_3080_12gx8(),
        linux_nvidia_21_4090_24gx4_3060_12gx4(),
        linux_rocm_1_7800_16gx1(),
        macos_metal_2_m2_24g(),
        macos_metal_1_m1pro_21g(),
        linux_cpu_1(),
        linux_cpu_2(),
        linux_cpu_3(),
    ]

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768"],
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_bf16_end_in_cpu",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_with_30_workers(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    # worker_group1: 10 workers, each worker has 16 GPUs with vram in GiB: 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 84, 90, 96, 102, 108, 114
    worker_group1 = create_workers_with_gpu_step(10, 1, 2000, 16, 24, 6)
    # worker_group2: 10 workers, each worker has 16 GPUs with vram in GiB: 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 68, 72
    worker_group2 = create_workers_with_gpu_step(10, 11, 2000, 16, 12, 4)
    # worker_group3: 10 workers, each worker has 8 GPUs with vram in GiB: 30, 40, 50, 60, 70, 80, 90, 100
    worker_group3 = create_workers_with_gpu_step(10, 21, 2000, 8, 30, 10)

    workers = worker_group1 + worker_group2 + worker_group3

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768"],
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_bf16_with_30_workers",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_with_end_in_no_candidate(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    # worker_group1: 10 workers, each worker has 16 GPUs with vram in GiB: 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 84, 90, 96, 102, 108, 114
    worker_group1 = create_workers_with_gpu_step(10, 1, 2000, 16, 24, 6)
    # worker_group2: 10 workers, each worker has 16 GPUs with vram in GiB: 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 68, 72
    worker_group2 = create_workers_with_gpu_step(10, 11, 2000, 16, 12, 4)
    # worker_group3: 10 workers, each worker has 8 GPUs with vram in GiB: 30, 40, 50, 60, 70, 80, 90, 100
    worker_group3 = create_workers_with_gpu_step(10, 21, 2000, 8, 30, 10)

    workers = worker_group1 + worker_group2 + worker_group3

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        cpu_offloading=False,
        backend_parameters=["--ctx-size=32768"],
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)

        assert_reference(
            "deepseek_r1_bf16_with_end_in_no_candidate",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_q8_0_with_end_with_workerx2x80gx8(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-Q8_0",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = create_workers_with_gpu_step(2, 1, 2000, 8, 80, 0)

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-Q8_0/DeepSeek-R1.Q8_0-00001-of-00015.gguf",
        cpu_offloading=True,
        distributable=True,
        backend_parameters=[],
    )

    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_q8_0_with_end_with_workerx2x80gx8",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_q8_0_with_ngl_with_end_in_multi_worker_multi_gpu(
    temp_dir,
):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-Q8_0",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = create_workers_with_gpu_step(2, 1, 2000, 8, 80, 0)

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-Q8_0/DeepSeek-R1.Q8_0-00001-of-00015.gguf",
        cpu_offloading=True,
        distributable=True,
        backend_parameters=["--ngl=50"],
    )

    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_q8_0_with_ngl_with_end_in_multi_worker_multi_gpu",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("enough_memory", [False, True], ids=["insufficient", "fits"])
async def test_schedule_with_ngl_end_in_partial_offload(temp_dir, enough_memory):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    if enough_memory:
        workers = create_workers_with_gpu_step(
            worker_count=1,
            worker_id_begin=45,
            ram_in_gib=2000,
            gpu_per_worker=2,
            gpu_begin_vram_in_gib=80,
            gpu_memory_increase_step_in_gib=0,
        )
    else:
        workers = [
            linux_nvidia_11_V100_32gx2(),
            linux_nvidia_12_A40_48gx2(),
            linux_nvidia_14_A100_40gx2(),
            linux_nvidia_8_3090_24gx8(),
            linux_nvidia_9_3090_24gx8(),
            linux_nvidia_10_3090_24gx8(),
        ]

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768", "--ngl=2"],
        distributed_inference_across_workers=False,
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            (
                "ngl_end_in_2layer_offload"
                if enough_memory
                else "ngl_end_in_partial_offload"
            ),
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_ngl_end_in_cpu_offload(temp_dir):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/bartowski_Meta-Llama-3.1-8B-Instruct-GGUF-Q8_0",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = [
        create_worker(
            1,
            22036840320,
            {0: 15275183032},
            SystemReserved(ram=2147483648, vram=1073741824),
        ),
        create_worker(
            2,
            67145928704,
            {0: 25757220864},
            SystemReserved(ram=2147483648, vram=1073741824),
        ),
    ]

    m = new_model(
        1,
        "Meta-Llama-3.1-8B-Instruct-Q8_0",
        1,
        huggingface_repo_id="bartowski/Meta-Llama-3.1-8B-Instruct-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="Meta-Llama-3.1-8B-Instruct-Q8_0.gguf",
        backend_parameters=["--ctx-size=8192", "--ngl=0"],
        distributed_inference_across_workers=True,
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "ngl_end_in_cpu_offload",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


@pytest.mark.asyncio
async def test_schedule_with_deepseek_r1_bf16_with_manual_selected_cant_offload_gpus(
    temp_dir,
):
    cache_dir = os.path.join(
        os.path.dirname(__file__),
        "../../../fixtures/estimates/unsloth_DeepSeek-R1-GGUF_DeepSeek-R1-BF16",
    )
    config = Config(
        token="test",
        jwt_secret_key="test",
        data_dir=temp_dir,
        cache_dir=cache_dir,
        huggingface_token="",
    )
    set_global_config(config)

    if not check_parser():
        pytest.skip("parser path is not available or version mismatch, skipping.")

    workers = [
        linux_nvidia_19_4090_24gx2(),
        linux_nvidia_11_V100_32gx2(),
        linux_nvidia_12_A40_48gx2(),
        linux_nvidia_14_A100_40gx2(),
        linux_nvidia_8_3090_24gx8(),
        linux_nvidia_15_4080_16gx8(),
    ]

    m = new_model(
        1,
        "DeepSeek-R1-GGUF",
        1,
        huggingface_repo_id="unsloth/DeepSeek-R1-GGUF",
        cpu_offloading=True,
        placement_strategy=PlacementStrategyEnum.SPREAD,
        huggingface_filename="DeepSeek-R1-BF16/DeepSeek-R1.BF16-00001-of-00030.gguf",
        backend_parameters=["--ctx-size=32768"],
        gpu_selector=GPUSelector(
            gpu_ids=[
                "host-5-4080:cuda:0",
                "host-5-4080:cuda:1",
                "host-5-4080:cuda:2",
                "host-5-4080:cuda:3",
                "host-5-4080:cuda:4",
                "host-5-4080:cuda:5",
                "host-5-4080:cuda:6",
                "host-5-4080:cuda:7",
                "host-2-4090:cuda:0",
                "host-2-4090:cuda:1",
            ]
        ),
    )
    instances = []
    resource_view = ResourceView(instances)

    resource_fit_selector = GGUFResourceFitSelector(
        m, instances, cache_dir, resource_view=resource_view
    )
    placement_scorer_spread = PlacementScorer(m, instances, resource_view=resource_view)

    with (
        patch(
            'tokenflash.scheduler.calculator._gguf_parser_command',
            side_effect=mock_gguf_parser_command,
        ),
        patch(
            'tokenflash.scheduler.calculator.list_repo',
            return_value=[{"name": m.huggingface_filename}],
        ),
    ):

        candidates = await resource_fit_selector.select_candidates(workers)
        candidates = await placement_scorer_spread.score(candidates)

        assert_reference(
            "deepseek_r1_bf16_with_manual_selected_cant_offload_gpus",
            workers,
            candidates,
            resource_fit_selector.get_messages(),
        )


async def mock_gguf_parser_command(
    model: Model, offload: GPUOffloadEnum = GPUOffloadEnum.Full, **kwargs
):
    gguf_parser_path = _parser_path()
    executable_command = await _gguf_parser_command(model, offload, **kwargs)
    executable_command[0] = gguf_parser_path
    executable_command.extend(["--cache-expiration", "438000h0m0s"])
    return executable_command


def create_worker(
    worker_id: int,
    ram: int,
    gpu_memorys: Dict[int, int],
    system_reserved: Optional[SystemReserved],
    is_uma: bool = False,
    gpu_vendor: Optional[ManufacturerEnum] = ManufacturerEnum.NVIDIA,
) -> Worker:
    gpu_type = manufacturer_to_backend(gpu_vendor)
    name = f"host{worker_id:02d}"
    return Worker(
        id=worker_id,
        name=name,
        hostname=name,
        ip=generate_random_ip(),
        port=random.randint(0, 65535),
        labels={},
        system_reserved=system_reserved,
        state="ready",
        status=WorkerStatus(
            memory=MemoryInfo(total=ram, is_unified_memory=is_uma),
            gpu_devices=[
                {
                    "uuid": generate_random_uuid(),
                    "name": "test",
                    "vendor": gpu_vendor,
                    "index": index,
                    "device_index": index,
                    "device_chip_index": 0,
                    "core": GPUCoreInfo(
                        total=0,
                    ),
                    "memory": MemoryInfo(
                        total=gpu_memory,
                        is_unified_memory=is_uma,
                    ),
                    "temperature": 0,
                    "type": gpu_type,
                }
                for index, gpu_memory in gpu_memorys.items()
            ],
        ),
    )


def create_workers_with_gpu_step(
    worker_count: int,
    worker_id_begin: int,
    ram_in_gib: int,
    gpu_per_worker: int = 16,
    gpu_begin_vram_in_gib: int = 24,
    gpu_memory_increase_step_in_gib: int = 6,
) -> List[Worker]:
    workers = []
    for wi in range(worker_count):
        worker_id = worker_id_begin + wi
        gpu_memorys = {
            i: (gpu_begin_vram_in_gib + i * gpu_memory_increase_step_in_gib) * 1024**3
            for i in range(gpu_per_worker)
        }
        w = create_worker(
            worker_id, ram_in_gib * 1024**3, gpu_memorys, SystemReserved(ram=0, vram=0)
        )
        workers.append(w)

    return workers


def generate_random_ip() -> str:
    return f"{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(0, 255)}"


def generate_random_uuid() -> str:
    return str(uuid.uuid4())
