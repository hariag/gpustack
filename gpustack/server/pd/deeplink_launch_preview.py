"""Offline native-role projection for a reviewed DeepLink 1P1D pair."""

from dataclasses import dataclass
from datetime import datetime
import json
from typing import Mapping, Sequence

from gpustack.schemas.deeplink import DeepLinkC500To6000D
from gpustack.schemas.models import BackendEnum
from gpustack.schemas.pd_mode_resolution import PDResolvedRole
from gpustack.server.pd.deeplink_artifacts import (
    Flavor,
    ReviewedRoleArtifact,
    Role,
    RoleArtifactObservation,
    StagedRoleArtifact,
    review_role_artifacts,
)

_MANAGED_SLOTS = (
    "verified_model_path",
    "worker_ip",
    "port",
    "nixl_side_channel_port",
    "net_device",
)


@dataclass(frozen=True)
class StagedEngineLaunchPreview:
    """This object may be inspected; it is not an execution or admission plan."""

    resolved_role: PDResolvedRole
    binding: StagedRoleArtifact
    expected_kv_layout: str
    expected_hma_enabled: bool
    managed_slots: tuple[str, ...] = _MANAGED_SLOTS


def preview_reviewed_deeplink_launch(
    profile: DeepLinkC500To6000D,
    flavor: Flavor,
    *,
    allowlist: Sequence[ReviewedRoleArtifact] = (),
    observations: Sequence[RoleArtifactObservation] = (),
    current_generations: Mapping[int, int] | None = None,
    now: datetime,
) -> dict[Role, StagedEngineLaunchPreview]:
    """Project immutable review facts without using user launch overrides.

    Inputs must come from a future authenticated internal caller. The resolver
    checks supplied facts for exactness and freshness; it does not establish
    their origin. No public route, database, catalog, token or worker uses
    this helper. Slot values deliberately remain unresolved.
    """
    bindings = review_role_artifacts(
        profile,
        flavor,
        allowlist=allowlist,
        observations=observations,
        current_generations=current_generations,
        now=now,
    )
    return {
        role: _preview_role(role, binding, profile, flavor)
        for role, binding in bindings.items()
    }


def _connector(role: Role, flavor: Flavor) -> dict:
    kv_role = "kv_producer" if role == "prefill" else "kv_consumer"
    nixl = {
        "kv_connector": "NixlConnector",
        "kv_role": kv_role,
        "kv_buffer_device": "cpu",
        "kv_load_failure_policy": "fail",
        "enable_permute_local_kv": False,
        "kv_connector_extra_config": {
            "backends": ["UCX"],
            "enforce_handshake_compat": True,
        },
    }
    if flavor == "plain" or role == "decode":
        return nixl
    return {
        "kv_connector": "MultiConnector",
        "kv_role": kv_role,
        "kv_buffer_device": "cpu",
        "kv_load_failure_policy": "fail",
        "kv_connector_extra_config": {
            "connectors": [
                nixl,
                {"kv_connector": "LMCacheConnectorV1", "kv_role": "kv_both"},
            ],
        },
    }


def _preview_role(
    role: Role,
    binding: StagedRoleArtifact,
    profile: DeepLinkC500To6000D,
    flavor: Flavor,
) -> StagedEngineLaunchPreview:
    endpoint = profile.prefill if role == "prefill" else profile.decode
    contract = endpoint.kv
    plain = flavor == "plain"
    # Match VLLMServer._start: entrypoint is separate from model path and argv.
    entrypoint = ["vllm", "serve"]
    args = [
        "--dtype",
        contract.model_dtype,
        "--kv-cache-dtype",
        contract.kv_dtype,
        "--attention-backend",
        contract.attention_backend,
        "--tensor-parallel-size",
        str(contract.tensor_parallel_size),
        "--block-size",
        str(contract.block_size),
        "--kv-transfer-config",
        json.dumps(_connector(role, flavor), sort_keys=True),
    ]
    if plain:
        args.append("--enable-prefix-caching")
    else:
        args.extend(["--disable-hybrid-kv-cache-manager", "--no-enable-prefix-caching"])
    env = {
        "UCX_TLS": "tcp",
        "UCX_PROTO_ENABLE": "y",
        "UCX_NET_DEVICES": "{{net_device}}",
        "VLLM_NIXL_SIDE_CHANNEL_HOST": "{{worker_ip}}",
        "VLLM_NIXL_SIDE_CHANNEL_PORT": "{{nixl_side_channel_port}}",
    }
    if not plain and role == "prefill":
        env.update(
            LMCACHE_LOCAL_CPU="True",
            LMCACHE_MAX_LOCAL_CPU_SIZE="2.0",
            LMCACHE_CHUNK_SIZE="256",
        )
    resolved = PDResolvedRole(
        backend=BackendEnum.VLLM.value,
        backend_version=endpoint.vllm_version,
        image_name=binding.artifact.pull_reference,
        image_source="staged_artifact_review",
        command_source="staged_vllm_entrypoint",
        entrypoint=entrypoint,
        required_args=args,
        required_env=env,
        artifact=binding.artifact,
        launch_preview=[
            *entrypoint,
            "{{verified_model_path}}",
            "--host",
            "{{worker_ip}}",
            "--port",
            "{{port}}",
            *args,
        ],
    )
    return StagedEngineLaunchPreview(resolved, binding, contract.kv_layout, plain)
