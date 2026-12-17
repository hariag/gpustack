from datetime import timedelta
import json

import pytest

from gpustack.schemas.pd_mode_resolution import PDResolvedRole
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_launch_preview import preview_reviewed_deeplink_launch
from hack.deeplink.test_role_artifacts import NOW, _digest, _fixtures


def _preview(profile, reviews=(), facts=(), flavor="plain", generations=None):
    return preview_reviewed_deeplink_launch(
        profile,
        flavor,
        allowlist=reviews,
        observations=facts,
        current_generations={1: 5, 2: 5} if generations is None else generations,
        now=NOW,
    )


def _kv(resolved):
    return json.loads(
        resolved.required_args[resolved.required_args.index("--kv-transfer-config") + 1]
    )


def _check_nixl(config, role):
    assert config == {
        "kv_connector": "NixlConnector",
        "kv_role": role,
        "kv_buffer_device": "cpu",
        "kv_load_failure_policy": "fail",
        "enable_permute_local_kv": False,
        "kv_connector_extra_config": {
            "backends": ["UCX"],
            "enforce_handshake_compat": True,
        },
    }


def test_no_artifact_approval_returns_no_launch_preview():
    profile, _, _ = _fixtures()
    with pytest.raises(DeepLinkArtifactMismatch, match="missing or ambiguous"):
        _preview(profile)


def test_plain_native_engine_projection_preserves_immutable_bindings():
    profile, reviews, facts = _fixtures()
    previews = _preview(profile, reviews, facts)
    assert set(previews) == {"prefill", "decode"}
    for role, preview in previews.items():
        resolved = preview.resolved_role
        assert isinstance(resolved, PDResolvedRole)
        assert resolved.backend == "vLLM" and resolved.backend_version == "0.30.0"
        assert resolved.pull_reference == getattr(profile, role).image
        assert resolved.entrypoint == ["vllm", "serve"]
        assert resolved.run_command is None
        assert resolved.launch_preview == [
            "vllm",
            "serve",
            "{{verified_model_path}}",
            "--host",
            "{{worker_ip}}",
            "--port",
            "{{port}}",
            *resolved.required_args,
        ]
        assert resolved.required_args[:10] == [
            "--dtype",
            "float16",
            "--kv-cache-dtype",
            "float16",
            "--attention-backend",
            "FLASH_ATTN",
            "--tensor-parallel-size",
            "1",
            "--block-size",
            "16",
        ]
        assert resolved.required_args[-1] == "--enable-prefix-caching"
        assert resolved.required_env == {
            "UCX_TLS": "tcp",
            "UCX_PROTO_ENABLE": "y",
            "UCX_NET_DEVICES": "{{net_device}}",
            "VLLM_NIXL_SIDE_CHANNEL_HOST": "{{worker_ip}}",
            "VLLM_NIXL_SIDE_CHANNEL_PORT": "{{nixl_side_channel_port}}",
        }
        assert preview.expected_kv_layout == "LBHNC" and preview.expected_hma_enabled
        assert preview.binding.worker_generation == 5
        _check_nixl(
            _kv(resolved), "kv_producer" if role == "prefill" else "kv_consumer"
        )
    assert previews["prefill"].binding.worker_id != previews["decode"].binding.worker_id
    assert previews["decode"].binding.managed_overlay_digest == _digest("a")


def test_composed_preview_applies_cpu_lmcache_only_to_prefill():
    profile, reviews, facts = _fixtures("lmcache-composed")
    previews = _preview(profile, reviews, facts, flavor="lmcache-composed")
    for preview in previews.values():
        assert not preview.expected_hma_enabled
        assert preview.resolved_role.required_args[-2:] == [
            "--disable-hybrid-kv-cache-manager",
            "--no-enable-prefix-caching",
        ]
    prefill, decode = [previews[name].resolved_role for name in ("prefill", "decode")]
    config = _kv(prefill)
    assert config["kv_connector"] == "MultiConnector"
    assert config["kv_role"] == "kv_producer"
    assert config["kv_load_failure_policy"] == "fail"
    nixl, lmcache = config["kv_connector_extra_config"]["connectors"]
    _check_nixl(nixl, "kv_producer")
    assert lmcache == {"kv_connector": "LMCacheConnectorV1", "kv_role": "kv_both"}
    assert prefill.required_env["LMCACHE_LOCAL_CPU"] == "True"
    assert not any(key.startswith("LMCACHE_") for key in decode.required_env)
    _check_nixl(_kv(decode), "kv_consumer")


def test_reviewed_derived_digest_is_not_replaced_by_base_at_preview():
    profile, reviews, facts = _fixtures()
    launch = "review.invalid/6kd-corrected@" + _digest("3")
    derived = reviews[1].runtime.model_copy(
        update={"launch_manifest": launch, "overlay_digest": None}
    )
    reviews[1] = reviews[1].model_copy(update={"runtime": derived})
    facts[1] = facts[1].model_copy(update={"runtime": derived})
    decode = _preview(profile, reviews, facts)["decode"]
    assert decode.resolved_role.pull_reference == launch
    assert decode.resolved_role.artifact.manifest_digest == _digest("3")
    assert decode.binding.managed_overlay_digest is None


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"measured_at": NOW - timedelta(minutes=6)}, "observation time"),
        ({"worker_generation": 6}, "generation"),
        ({"compatibility_digest": _digest("f")}, "compatibility"),
    ],
)
def test_invalid_observed_runtime_blocks_both_roles(changes, error):
    profile, reviews, facts = _fixtures()
    facts[1] = facts[1].model_copy(update=changes)
    with pytest.raises(DeepLinkArtifactMismatch, match=error):
        _preview(profile, reviews, facts)
