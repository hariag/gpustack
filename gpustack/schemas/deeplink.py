"""Review-only contract for the DeepLink C500-to-6000D experiment."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
PinnedImage = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}$"),
]
NVIDIA_DECODE_IMAGE = (
    "docker.io/vllm/vllm-openai"
    "@sha256:ad78b2a8b0eaa8f9da1b9a81dcf38395213c754d2dc795456da3e09b8cb327d2"
)
DEEPLINK_STAGED_REJECTION = (
    "DeepLink C500-to-6000D is staged only: a server-verified live KV-transfer "
    "attestation and a role-specific launch resolver are required."
)


class DeepLinkKVContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # These are content digests, not mutable tags.
    model: Literal["Qwen/Qwen3-0.6B"]
    weights_digest: Digest
    tokenizer_digest: Digest
    attention_backend: Literal["FLASH_ATTN"]
    model_dtype: Literal["float16"]
    kv_dtype: Literal["float16"]
    kv_layout: Literal["LBHNC"]
    block_size: Literal[16]
    tensor_parallel_size: Literal[1]
    transfer: Literal["read"]


class _DeepLinkEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vllm_version: Literal["0.30.0"]
    image: PinnedImage
    kv: DeepLinkKVContract


class DeepLinkPrefill(_DeepLinkEndpoint):
    role: Literal["prefill"]
    vendor: Literal["metax"]
    accelerator: Literal["C500"]
    runtime: Literal["maca"]


class DeepLinkDecode(_DeepLinkEndpoint):
    role: Literal["decode"]
    vendor: Literal["nvidia"]
    accelerator: Literal["RTX PRO 6000D"]
    runtime: Literal["cuda"]
    image: Literal[NVIDIA_DECODE_IMAGE]


class DeepLinkC500To6000D(BaseModel):
    """An input specification, never proof that the workers ran this contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: Literal["deeplink-c500-to-6000d"]
    transport: Literal["nixl-ucx-tcp-cpu"]
    prefill: DeepLinkPrefill
    decode: DeepLinkDecode

    @model_validator(mode="after")
    def validate_pair(self) -> "DeepLinkC500To6000D":
        if self.prefill.image.rsplit("@", 1)[1] == self.decode.image.rsplit("@", 1)[1]:
            raise ValueError("DeepLink role images must have distinct manifest digests")
        if self.prefill.kv != self.decode.kv:
            raise ValueError(
                "DeepLink role model, tokenizer and KV contracts must match"
            )
        return self


class DeepLinkBW150KVContract(DeepLinkKVContract):
    """Requested vLLM 0.33 host-staged wire compatibility; not an attestation."""

    attention_backend: Literal["TRITON_ATTN"]
    kv_layout: Literal["LBNHC"]


class _DeepLinkBW150Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    vllm_version: Literal["0.33.0"]
    image: PinnedImage
    kv: DeepLinkBW150KVContract


class DeepLinkBW150Prefill(_DeepLinkBW150Endpoint):
    role: Literal["prefill"]
    vendor: Literal["hygon"]
    accelerator: Literal["BW150"]
    runtime: Literal["dcu"]


class DeepLinkBW150Decode(_DeepLinkBW150Endpoint):
    role: Literal["decode"]
    vendor: Literal["nvidia"]
    accelerator: Literal["RTX PRO 6000D"]
    runtime: Literal["cuda"]


class DeepLinkBW150To6000D(BaseModel):
    """A separate scoped input for the 0.33 BW150->6000D compatibility lab.

    Local Docker IDs do not establish a registry child manifest or prove the
    running code. No scheduler admission, production or strict DLInfer claim.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: Literal["deeplink-bw150-to-6000d"]
    transport: Literal["nixl-ucx-tcp-cpu"]
    prefill: DeepLinkBW150Prefill
    decode: DeepLinkBW150Decode

    @model_validator(mode="after")
    def validate_pair(self) -> "DeepLinkBW150To6000D":
        if self.prefill.image.rsplit("@", 1)[1] == self.decode.image.rsplit("@", 1)[1]:
            raise ValueError("DeepLink role images must have distinct manifest digests")
        if self.prefill.kv != self.decode.kv:
            raise ValueError(
                "DeepLink role model, tokenizer and KV contracts must match"
            )
        return self


class DeepLinkBW150LocalDecode(_DeepLinkBW150Endpoint):
    role: Literal["decode"]
    vendor: Literal["hygon"]
    accelerator: Literal["BW150"]
    runtime: Literal["dcu"]


class DeepLinkBW150LocalPD(BaseModel):
    """Same-host composed PD, for review only; device placement is not input proof."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: Literal["deeplink-bw150-local-pd"]
    transport: Literal["nixl-ucx-tcp-cpu"]
    prefill: DeepLinkBW150Prefill
    decode: DeepLinkBW150LocalDecode

    @model_validator(mode="after")
    def validate_pair(self) -> "DeepLinkBW150LocalPD":
        if self.prefill.image != self.decode.image:
            raise ValueError("BW150 local PD must share the reviewed base manifest")
        if self.prefill.kv != self.decode.kv:
            raise ValueError(
                "DeepLink role model, tokenizer and KV contracts must match"
            )
        return self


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


DeepLinkStagedProfile = Annotated[
    DeepLinkC500To6000D
    | DeepLinkBW150To6000D
    | DeepLinkBW150LocalPD
    | DeepLinkBW150LocalStagedLab,
    Field(discriminator="profile"),
]


def staged_rejection(profile: DeepLinkStagedProfile) -> str:
    if isinstance(profile, DeepLinkBW150LocalStagedLab):
        return (
            "DeepLink BW150 DLSlime staged host is not available for public deployment."
        )
    if isinstance(profile, DeepLinkBW150LocalPD):
        return (
            "DeepLink BW150 local PD is staged only: current distinct device "
            "observations, live KV-transfer attestation and a launch resolver are required."
        )
    if isinstance(profile, DeepLinkBW150To6000D):
        return (
            "DeepLink BW150-to-6000D is staged only: a server-verified live "
            "KV-transfer attestation and a role-specific launch resolver are required."
        )
    return DEEPLINK_STAGED_REJECTION
