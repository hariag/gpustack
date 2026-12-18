"""Offline C500 → BW150 role-plan review. No launch or admission API."""
from dataclasses import astuple, dataclass
from datetime import datetime
from hashlib import sha256
import json
import re

from v033_abi_review import RoleObservation, _shared_signature, _validate_role, _valid_digest

PROFILE = "c500-bw150-v033-tcp-review-v1"


@dataclass(frozen=True)
class RoleArtifacts:
    image: str
    build: str
    transport: str


@dataclass(frozen=True)
class Recipe:
    prefill: RoleArtifacts
    decode: RoleArtifacts
    model: str
    tokenizer: str
    mode: str
    enabled: bool = False


@dataclass(frozen=True)
class RolePlan:
    runtime: RoleObservation
    tenant: str
    deployment: str
    salt_scope_digest: str
    transport: str
    gpu_prefix_events: bool
    lmcache_cpu: bool
    recompute_on_miss: bool


def review_recipe(recipe: Recipe, prefill: RolePlan, decode: RolePlan, *,
                  active_generations: dict[int, int], now: datetime) -> str:
    """Correlate plans against independently supplied pins, never authorize them.

    Runtime observations must be collected over the authenticated control plane;
    pins must come from a trusted release manifest, not the candidate payload.
    The output is a review ID, not a wire compatibility or attestation token.
    """
    if recipe.enabled is not False:
        raise ValueError("offline recipe cannot be enabled")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("expected trusted timezone-aware review time")
    scopes = (prefill.tenant, prefill.deployment)
    if (not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", x)
                for x in scopes)
            or scopes != (decode.tenant, decode.deployment)
            or not _valid_digest(prefill.salt_scope_digest)
            or prefill.salt_scope_digest != decode.salt_scope_digest):
        raise ValueError("tenant, deployment or salt scope mismatch")
    if prefill.runtime.worker_id == decode.runtime.worker_id:
        raise ValueError("distinct workers required for this directed recipe")
    tiers = {
        "pd": (False, False),
        "gpu-kv-aware": (True, False),
        "prefill-lmcache-cpu": (False, True),
    }
    if not isinstance(recipe.mode, str) or recipe.mode not in tiers:
        raise ValueError("unsupported cache mode")
    for plan, role, device, artifacts, expected_tier in (
        (prefill, "prefill", "C500", recipe.prefill, tiers[recipe.mode]),
        (decode, "decode", "BW150", recipe.decode, (False, False)),
    ):
        runtime = plan.runtime
        _validate_role(runtime, role, device, active_generations, now)
        pins = astuple(artifacts)
        actual = (runtime.oci_manifest_digest, runtime.effective_build_digest,
                  runtime.loaded_transport_digest)
        if not all(_valid_digest(pin) for pin in pins) or pins != actual:
            raise ValueError("role artifact pins do not match runtime")
        if (plan.transport != "ucx-tcp-host-staged" or
                plan.recompute_on_miss is not False):
            raise ValueError("unexpected transport or silent handoff recompute")
        gpu, cpu = expected_tier
        if plan.gpu_prefix_events is not gpu or plan.lmcache_cpu is not cpu:
            raise ValueError("unexpected cache tier for role")
    p, d = prefill.runtime.abi, decode.runtime.abi
    p_wire = _shared_signature(p)
    if (p_wire != _shared_signature(d) or p.block_size != 16 or
            (p.model_digest, p.tokenizer_digest) != (recipe.model, recipe.tokenizer)):
        raise ValueError("runtime wire ABI or release model pins mismatch")
    payload = [PROFILE, recipe.mode, p_wire, scopes, prefill.salt_scope_digest,
               astuple(recipe.prefill), astuple(recipe.decode),
               [prefill.runtime.worker_id, prefill.runtime.generation],
               [decode.runtime.worker_id, decode.runtime.generation]]
    return "sha256:" + sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
