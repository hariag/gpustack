"""GPUStack launch-contract checks; no GPU or registry access."""

import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gpustack.schemas.models import (
    DisaggregationSpec,
    Model,
    RoleSpec,
    SourceEnum,
    servable_instances,
)
from gpustack.schemas.pd_modes import PDRouterMembershipUpdateEnum
from gpustack.server.pd.router_membership import (
    expected_router_peers,
    membership_policy,
    router_refresh_ready,
)
from gpustack.utils.pd_router_membership import router_peer_snapshot
from gpustack.worker.backends.custom import _MANAGED_ROUTER_COMMAND_SCRIPT
from gpustack.worker.pd_router import (
    PeerAddress,
    RouterPeersUnavailable,
    apply_managed_router,
    group_peer_addresses,
    managed_router_health_path,
    render_router,
)
from hack.deeplink.gpustack_profile import ROUTER_ENTRYPOINT, staged_router_profile

IMAGE = "example.test/fixture/deeplink@sha256:" + "9" * 64
VALUES = {"worker_ip": "127.0.0.1", "port": 18000, "model_name": "fixture-model"}
IPS = {1: "127.0.0.2", 2: "127.0.0.3", 3: "127.0.0.4", 4: "127.0.0.5"}


def member(idx, role, worker, port, **overrides):
    return SimpleNamespace(
        **{
            "id": idx,
            "role": role,
            "worker_id": worker,
            "port": port,
            "group_id": "one",
            "state": "running",
            **overrides,
        }
    )


def bound_model():
    model = Model(
        id=48,
        name=VALUES["model_name"],
        backend="vLLM",
        source=SourceEnum.HUGGING_FACE,
        huggingface_repo_id="Qwen/Qwen3-0.6B",
        owner_principal_id=1,
        roles=[
            RoleSpec(name="prefill"),
            RoleSpec(name="decode"),
            RoleSpec(name="router"),
        ],
        # No catalog registrations are changed by this test. An already
        # resolved model carries its own immutable launch recipe.
        disaggregation=DisaggregationSpec(mode="custom"),
    )
    model._frozen_pd_mode = staged_router_profile(IMAGE)
    return model


@pytest.mark.parametrize("image", ["router:latest", "router@sha256:0000", ""])
def test_staged_profile_requires_exact_digest(image):
    with pytest.raises(ValueError, match="pinned by digest"):
        staged_router_profile(image)


@pytest.mark.asyncio
async def test_native_plan_refresh_excludes_old_peer_identity_and_routerless_group():
    model = bound_model()
    mode = model._frozen_pd_mode
    assert membership_policy(model) == PDRouterMembershipUpdateEnum.RESTART
    assert managed_router_health_path(model, "router") == "/health"

    p = member(1, "prefill", 1, 8001)
    p2 = member(2, "prefill", 2, 8002)
    d = member(3, "decode", 3, 8003)
    router = member(4, "router", 4, 18000)
    ignored = [
        member(5, "prefill", 1, 9991, draining_since=True),
        member(6, "decode", 2, 9992, group_id="another"),
        member(7, "decode", 3, 9993, state="starting"),
    ]

    def render(members):
        return render_router(mode, VALUES, group_peer_addresses(members, "one", IPS))

    original = [p, p2, d, router, *ignored]
    plan = render(original)
    assert plan.image == IMAGE
    assert plan.models_endpoint and not plan.metrics
    assert plan.command == [
        ROUTER_ENTRYPOINT,
        "--model",
        "fixture-model",
        "--host",
        "127.0.0.1",
        "--port",
        "18000",
        "--prefill",
        "http://127.0.0.2:8001",
        "--prefill",
        "http://127.0.0.3:8002",
        "--decode",
        "http://127.0.0.4:8003",
    ]
    projected = apply_managed_router(
        model,
        "router",
        peers=group_peer_addresses(original, "one", IPS),
        variables=VALUES,
    )
    assert projected.backend == "Custom"
    assert projected.image_name == IMAGE
    assert model.backend == "vLLM"
    previous = router_peer_snapshot(original, "one", IPS)
    session = AsyncMock()
    moved = [member(8, "prefill", 1, 8101), p2, d, router, *ignored]
    snapshot = await expected_router_peers(
        session, model, moved, "one", IPS, include_encoder=False
    )
    assert router_refresh_ready(model, snapshot, previous, include_encoder=False)
    assert "http://127.0.0.2:8101" in render(moved).command
    assert "http://127.0.0.2:8001" not in render(moved).command
    reused = [
        member(
            1,
            "prefill",
            1,
            8001,
            restart_count=1,
            last_restart_time=datetime.now(UTC),
        ),
        p2,
        d,
        router,
        *ignored,
    ]
    snapshot = await expected_router_peers(
        session, model, reused, "one", IPS, include_encoder=False
    )
    assert router_refresh_ready(model, snapshot, previous, include_encoder=False)
    assert snapshot != previous
    assert render(reused).command == plan.command
    assert servable_instances(model, [p, p2, d, router]) == [router]
    assert servable_instances(model, [p, p2]) == []
    with pytest.raises(RouterPeersUnavailable, match="decode"):
        render([p, p2, router, *ignored])


def test_entrypoint_accepts_direct_and_gpu_stack_wrapper_without_reparsing(
    tmp_path, monkeypatch
):
    # Project the image layout into a directory. The Python shim records
    # argv rather than opening any ports or treating data as shell input.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    entry = bindir / "deeplink-router"
    shutil.copy(Path(__file__).with_name("docker-entrypoint.sh"), entry)
    python = bindir / "python"
    python.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
    python.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + ":/usr/local/bin:/usr/bin:/bin")
    options = ["--model", "one name;still one argument", "--port", "18000"]
    direct = subprocess.run(
        [entry, *options], check=True, capture_output=True, text=True
    )
    wrapped = subprocess.run(
        [
            entry,
            "/bin/sh",
            "-c",
            _MANAGED_ROUTER_COMMAND_SCRIPT,
            "gpustack-pd-router",
            str(entry),
            *options,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert direct.stdout.splitlines() == [
        "-u",
        str(bindir / "../libexec/deeplink/router.py"),
        *options,
    ]
    assert wrapped.stdout == direct.stdout
    assert "PD router nofile limits" in wrapped.stderr
    refused = subprocess.run(
        [entry, "/bin/sh", "-c", "exit 0", "other", str(entry)],
        check=False,
        capture_output=True,
    )
    assert refused.returncode == 64


def test_gpu_stack_rendered_command_drives_real_sidecar_after_prefill_move(
    tmp_path, monkeypatch
):
    """Opt-in local HTTP integration: requires the pinned DLRouter env."""
    import json
    import os
    import shlex
    import socket
    from contextlib import contextmanager
    from time import monotonic, sleep
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    python = os.environ.get("DEEPLINK_ROUTER_TEST_PYTHON")
    upstream = os.environ.get("DEEPLINK_ROUTER_TEST_SOURCE")
    if not python or not upstream:
        pytest.skip("Set the independent pinned DeepLink sidecar test environment")
    from http_fixture import engine

    bindir = tmp_path / "bin"
    libexec = tmp_path / "libexec" / "deeplink"
    bindir.mkdir()
    libexec.mkdir(parents=True)
    entry = bindir / "deeplink-router"
    shutil.copy(Path(__file__).with_name("docker-entrypoint.sh"), entry)
    for module in ("router.py", "kv_residency.py", "kv_routing.py"):
        shutil.copy(Path(__file__).with_name(module), libexec / module)
    interpreter = bindir / "python"
    interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(python)} "$@"\n')
    interpreter.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + ":/usr/local/bin:/usr/bin:/bin")
    monkeypatch.setenv("PYTHONPATH", str(Path(upstream).resolve()))

    @contextmanager
    def run(prefill_url, decode_url, wrapped=False):
        from urllib.parse import urlsplit

        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        peers = {}
        for role, url in {"prefill": prefill_url, "decode": decode_url}.items():
            endpoint = urlsplit(url)
            peers[role] = [PeerAddress(endpoint.hostname, endpoint.port)]
        plan = render_router(
            staged_router_profile(IMAGE), {**VALUES, "port": port}, peers
        )
        argv = [str(entry), *plan.command[1:]]
        if wrapped:
            argv = [
                str(entry),
                "/bin/sh",
                "-c",
                _MANAGED_ROUTER_COMMAND_SCRIPT,
                "gpustack-pd-router",
                *argv,
            ]
        log = tmp_path / f"sidecar-{port}.log"
        with log.open("wb") as stream:
            process = subprocess.Popen(argv, stdout=stream, stderr=stream)
            try:
                url = f"http://127.0.0.1:{port}"
                deadline = monotonic() + 10
                while process.poll() is None and monotonic() < deadline:
                    try:
                        with urlopen(url + "/health", timeout=0.5) as reply:
                            if reply.status == 200:
                                break
                    except (URLError, TimeoutError):
                        sleep(0.05)
                else:
                    pytest.fail(log.read_text())
                request = Request(
                    url + "/v1/completions",
                    data=json.dumps({"model": VALUES["model_name"]}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                yield request
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=4)

    with (
        engine("P") as (old, old_calls, old_health),
        engine("D") as (decode, decodes, decode_health),
        engine("P") as (new, new_calls, new_health),
    ):
        for state in (old_health, decode_health, new_health):
            state["model"] = VALUES["model_name"]
        with (
            run(old, decode, wrapped=True) as request,
            urlopen(request, timeout=3) as reply,
        ):
            assert json.load(reply) == {"id": "D"}
        with run(new, decode) as request:
            with urlopen(request, timeout=3) as reply:
                assert json.load(reply) == {"id": "D"}

            def require_health(expected):
                health_url = request.full_url.rsplit("/v1/", 1)[0] + "/health"
                deadline = monotonic() + 12
                actual = None
                while monotonic() < deadline:
                    try:
                        with urlopen(health_url, timeout=1) as response:
                            actual = response.status
                    except HTTPError as error:
                        actual = error.code
                        error.close()
                    if actual == expected:
                        return
                    sleep(0.1)
                pytest.fail(f"Router health: expected {expected}, got {actual}")

            # A running Decode serving the wrong model must be excluded.
            decode_health["model"] = "unrelated"
            require_health(503)
            with pytest.raises(HTTPError) as rejected:
                urlopen(request, timeout=3)
            with rejected.value as error:
                assert error.code == 503
            assert len(old_calls) == len(new_calls) == 1
            assert len(decodes) == 2

            decode_health["model"] = VALUES["model_name"]
            require_health(200)
            with urlopen(request, timeout=3) as reply:
                assert json.load(reply) == {"id": "D"}
        assert len(old_calls) == 1 and len(new_calls) == 2
        assert len(decodes) == 3
