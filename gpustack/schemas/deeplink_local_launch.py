"""Internal BW150 local-runtime inputs; never an OCI registry attestation."""

from typing import Annotated, Literal
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    UUID4,
    model_validator,
)
from gpustack.schemas.deeplink import Digest, PinnedImage
from gpustack.schemas.deeplink_inventory import NativeBW150Device


class BW150LocalRuntimeArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    profile_digest: Digest
    base_manifest: PinnedImage
    image_config_digest: Digest
    role_program_digest: Digest
    native_lmcache_digest: Digest
    input_tree_digest: Digest


class BW150BoundRole(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    role: Literal["prefill", "decode"]
    worker_id: PositiveInt
    worker_uuid: str = Field(min_length=1)
    server_generation: UUID4
    server_sequence: PositiveInt
    received_at: AwareDatetime
    device: NativeBW150Device
    artifact: BW150LocalRuntimeArtifact


class BW150LocalRolePair(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    prefill: BW150BoundRole
    decode: BW150BoundRole

    @model_validator(mode="after")
    def matching_binding(self):
        a, b = self.prefill, self.decode
        if a.role != "prefill" or b.role != "decode":
            raise ValueError("wrong native role")
        if (
            a.worker_id,
            a.worker_uuid,
            a.server_generation,
            a.server_sequence,
            a.received_at,
            a.artifact,
        ) != (
            b.worker_id,
            b.worker_uuid,
            b.server_generation,
            b.server_sequence,
            b.received_at,
            b.artifact,
        ):
            raise ValueError("roles do not share the same current worker and artifact")
        if any(
            getattr(a.device, k) == getattr(b.device, k)
            for k in ("gpu_uuid", "pci_bdf", "gpu_index")
        ):
            raise ValueError("roles must bind distinct BW150 devices")
        return self


class BW150ScheduledPair(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: PositiveInt
    revision_id: PositiveInt
    execution_id: Annotated[str, Field(min_length=1)]
    prefill_instance_id: PositiveInt
    decode_instance_id: PositiveInt
    pair: BW150LocalRolePair


# Per-instance ports are allocated through the existing Worker reservation ledger.
BW150_NATIVE_PORT_BANDS = (
    "kv_side_channel",
    "deeplink_lmcache",
    "deeplink_lmcache_http",
)

Port = Annotated[int, Field(ge=1024, le=65535)]


class BW150RolePorts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    api: Port
    nixl: Port
    lmcache: Port
    lmcache_http: Port

    @model_validator(mode="after")
    def distinct_ports(self):
        if len({self.api, self.nixl, self.lmcache, self.lmcache_http}) != 4:
            raise ValueError("BW150 role ports must be distinct")
        return self


class BW150RoleStart(BaseModel):
    """Private inputs for one role from a committed scheduler placement."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: PositiveInt
    revision_id: PositiveInt
    execution_id: Annotated[str, Field(min_length=1)]
    model_instance_id: PositiveInt
    role_binding: BW150BoundRole
    ports: BW150RolePorts
