"""Private BW150 staged-host contracts; not admitted by the public PD schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from gpustack.schemas.deeplink import (
    DeepLinkBW150LocalDecode,
    DeepLinkBW150Prefill,
    Digest,
    PinnedImage,
)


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
