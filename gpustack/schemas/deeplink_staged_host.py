"""Private BW150 staged-host contracts; not admitted by the public PD schema."""

from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    UUID4,
    model_validator,
)

from gpustack.schemas.deeplink import (
    DeepLinkBW150LocalDecode,
    DeepLinkBW150Prefill,
    Digest,
    PinnedImage,
)
from gpustack.schemas.deeplink_inventory import NativeBW150Device


class DeepLinkBW150LocalStagedLab(BaseModel):
    """A same-host staged transport input, separate from native NIXL."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    profile: Literal["deeplink-bw150-local-staged-lab"]
    transport: Literal["dlslime-staged-host"]
    prefill: DeepLinkBW150Prefill
    decode: DeepLinkBW150LocalDecode

    @model_validator(mode="after")
    def validate_pair(self):
        if self.prefill.image != self.decode.image:
            raise ValueError("staged BW150 roles must share a base manifest")
        if self.prefill.kv != self.decode.kv:
            raise ValueError("staged BW150 roles must share the KV contract")
        return self


class BW150StagedRuntimeArtifact(BaseModel):
    """Independent reviewed host-staged inputs, never a native LMCache ABI."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    transport: Literal["dlslime-staged-host"]
    profile_digest: Digest
    base_manifest: PinnedImage
    image_config_digest: Digest
    role_program_digest: Digest
    staged_plugin_manifest_digest: Digest
    sidecar_program_digest: Digest
    input_tree_digest: Digest
    model_tree_v1_digest: Digest


class BW150StagedBoundRole(BaseModel):
    """Private binding of a reviewed staged artifact to a current device."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    role: Literal["prefill", "decode"]
    worker_id: PositiveInt
    worker_uuid: Annotated[str, Field(min_length=1)]
    server_generation: UUID4
    server_sequence: PositiveInt
    received_at: AwareDatetime
    device: NativeBW150Device
    artifact: BW150StagedRuntimeArtifact
    minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]

    @model_validator(mode="after")
    def device_has_reviewed_capacity(self):
        if self.device.memory_bytes < self.minimum_vram_bytes:
            raise ValueError("staged role lacks reviewed physical VRAM")
        return self


class BW150StagedRolePair(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    prefill: BW150StagedBoundRole
    decode: BW150StagedBoundRole

    @model_validator(mode="after")
    def matching_binding(self):
        a, b = self.prefill, self.decode
        if (a.role, b.role) != ("prefill", "decode"):
            raise ValueError("wrong staged role")
        fields = (
            "worker_id",
            "worker_uuid",
            "server_generation",
            "server_sequence",
            "received_at",
            "artifact",
        )
        if any(getattr(a, key) != getattr(b, key) for key in fields):
            raise ValueError("staged roles require same current Worker and artifact")
        if any(
            getattr(a.device, key) == getattr(b.device, key)
            for key in ("gpu_uuid", "pci_bdf", "gpu_index")
        ):
            raise ValueError("staged roles require distinct physical devices")
        if (a.device.device_index, a.device.device_chip_index) == (
            b.device.device_index,
            b.device.device_chip_index,
        ):
            raise ValueError("staged roles require distinct device/chip positions")
        return self


class BW150StagedScheduledPair(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: PositiveInt
    revision_id: PositiveInt
    execution_id: Annotated[str, Field(min_length=1)]
    prefill_instance_id: PositiveInt
    decode_instance_id: PositiveInt
    pair: BW150StagedRolePair

    @model_validator(mode="after")
    def distinct_instances(self):
        if self.prefill_instance_id == self.decode_instance_id:
            raise ValueError("staged roles require distinct instances")
        return self


class BW150StagedRolePorts(BaseModel):
    """The API port is the only reservation; sidecars own private listeners."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    api: Annotated[int, Field(strict=True, ge=1024, le=65535)]


class BW150StagedRolePreparationV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: PositiveInt
    revision_id: PositiveInt
    model_instance_id: PositiveInt
    execution_id: Annotated[str, Field(min_length=1)]
    restart_count: NonNegativeInt
    role: Literal["prefill", "decode"]
    transport: Literal["dlslime-staged-host"]
    named_port_bands: tuple[()] = ()


class BW150StagedRoleStartV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    model_id: PositiveInt
    revision_id: PositiveInt
    model_instance_id: PositiveInt
    execution_id: Annotated[str, Field(min_length=1)]
    restart_count: NonNegativeInt
    role_binding: BW150StagedBoundRole
    ports: BW150StagedRolePorts
    resolved_model_path: Annotated[str, Field(min_length=1)]
    accelerator: Literal["BW150"]
    runtime: Literal["dcu"]
    transport: Literal["dlslime-staged-host"]
