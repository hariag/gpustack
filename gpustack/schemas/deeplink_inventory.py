"""Native BW150 inventory for review only. Not an admission attestation."""

from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    UUID4,
    model_validator,
)

PROTOCOL = "bw150-inventory-v1"
REGISTER_HEADER = "X-GPUStack-Native-Inventory-Protocol"
CAPABILITY_HEADER = "X-GPUStack-Native-Inventory-Capability"
SEQUENCE_HEADER = "X-GPUStack-Native-Inventory-Sequence"


class NativeBW150Device(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    gpu_uuid: Annotated[str, StringConstraints(pattern=r"^GPU-[1-9a-f][0-9a-f]{0,15}$")]
    pci_bdf: Annotated[
        str, StringConstraints(pattern=r"^[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]$")
    ]
    gpu_index: NonNegativeInt
    device_index: NonNegativeInt
    device_chip_index: NonNegativeInt
    memory_bytes: PositiveInt


class NativeBW150Inventory(BaseModel):
    """A snapshot from the worker process, with server-bound receipt metadata.

    Process incarnation is a diagnostic identifier, not a server-issued generation.
    It must not be used by itself to admit a deployment.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    process_incarnation: UUID4
    collected_at: AwareDatetime
    devices: tuple[NativeBW150Device, ...] = Field(min_length=1)
    worker_id: PositiveInt | None = None
    worker_uuid: Annotated[str, StringConstraints(min_length=1)] | None = None
    server_received_at: AwareDatetime | None = None
    server_generation: UUID4 | None = None
    server_sequence: PositiveInt | None = None

    @model_validator(mode="after")
    def distinct_devices(self) -> "NativeBW150Inventory":
        for field in ("gpu_uuid", "pci_bdf", "gpu_index"):
            if len({getattr(device, field) for device in self.devices}) != len(
                self.devices
            ):
                raise ValueError("ambiguous native BW150 inventory")
        if len({(d.device_index, d.device_chip_index) for d in self.devices}) != len(
            self.devices
        ):
            raise ValueError("ambiguous native device/chip position")
        return self
