"""Offline review of a directed BW150 to 6000D vLLM 0.33 ABI.

Inputs must come from a separately authenticated runtime collector. This
module performs no attestation, deployment, GPU check, or allowlisting.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_MAX_AGE = timedelta(minutes=5)


@dataclass(frozen=True)
class WireABI:
    """Shared inference and wire properties; excludes vendor build metadata."""

    vllm: str
    connector: str
    protocol: int
    nixl: str
    layout: str
    attention: str
    dtype: str
    kv_dtype: str
    tensor_parallel: int
    block_size: int
    kv_heads: int
    head_size: int
    model_digest: str
    tokenizer_digest: str
    hybrid_manager: bool


@dataclass(frozen=True)
class RoleObservation:
    role: str
    device: str
    worker_id: int
    generation: int
    measured_at: datetime
    oci_manifest_digest: str
    effective_build_digest: str
    loaded_transport_digest: str
    abi: WireABI


def _validate_role(observation, role, device, active_generations, now):
    if (observation.role, observation.device) != (role, device):
        raise ValueError("wrong role or accelerator")
    if (
        type(observation.worker_id) is not int
        or observation.worker_id <= 0
        or type(observation.generation) is not int
        or observation.generation <= 0
        or active_generations.get(observation.worker_id) != observation.generation
    ):
        raise ValueError("worker generation is not current")
    if not isinstance(observation.measured_at, datetime) or (
        observation.measured_at.utcoffset() is None
        or not timedelta(0) <= now - observation.measured_at <= _MAX_AGE
    ):
        raise ValueError("runtime observation is not current")
    for digest in (
        observation.oci_manifest_digest,
        observation.effective_build_digest,
        observation.loaded_transport_digest,
    ):
        if not _valid_digest(digest):
            raise ValueError("missing exact role artifact digest")


def _valid_digest(digest):
    return bool(isinstance(digest, str) and _DIGEST.fullmatch(digest))


def _shared_signature(abi):
    if (
        abi.vllm, abi.connector, abi.protocol, abi.nixl,
        abi.layout, abi.attention, abi.dtype, abi.kv_dtype,
        abi.tensor_parallel, abi.hybrid_manager,
    ) != (
        "0.33.0", "NixlConnector", 15, "1.5.0",
        "LBNHC", "TRITON_ATTN", "float16", "float16", 1, False,
    ):
        raise ValueError("ABI outside the narrow review profile")
    if (
        type(abi.hybrid_manager) is not bool
        or any(
            type(n) is not int or n <= 0
            for n in (abi.protocol, abi.tensor_parallel, abi.block_size,
                      abi.kv_heads, abi.head_size)
        )
        or abi.block_size % 16
        or not _valid_digest(abi.model_digest)
        or not _valid_digest(abi.tokenizer_digest)
    ):
        raise ValueError("invalid shared ABI")
    return (
        abi.vllm, abi.connector, abi.protocol, abi.nixl, abi.layout,
        abi.attention, abi.dtype, abi.kv_dtype, abi.tensor_parallel,
        abi.block_size, abi.kv_heads, abi.head_size, abi.model_digest,
        abi.tokenizer_digest, abi.hybrid_manager,
    )


def review_directional_signature(prefill, decode, *, active_generations, now):
    """Return a review correlation digest, never an admission decision."""
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("expected trusted timezone-aware review time")
    _validate_role(prefill, "prefill", "BW150", active_generations, now)
    _validate_role(decode, "decode", "RTX PRO 6000D", active_generations, now)
    if prefill.worker_id == decode.worker_id:
        raise ValueError("expected two distinct directed workers")
    p_signature = _shared_signature(prefill.abi)
    if p_signature != _shared_signature(decode.abi):
        raise ValueError("observed inference ABIs differ")
    payload = json.dumps(
        ["deeplink-bw150-to-6000d-v033-abi-review-v1", p_signature],
        separators=(",", ":"),
    ).encode("ascii")
    return "sha256:" + sha256(payload).hexdigest()
