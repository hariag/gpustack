"""Local opt-in negotiation using the normally registered Worker credential."""

from __future__ import annotations

import os

from pydantic import BaseModel, ConfigDict, Field

EPOCH_REVIEW_PREFIX = "/review-only/worker-epoch"
_WORKER_REVIEW_ENV = "GPUSTACK_WORKER_GPU_EPOCH_REVIEW"


class GPUWorkerEpochConfirmationError(RuntimeError):
    """An explicitly opted-in process cannot serve its protected workload."""


class PendingEpoch(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    epoch: str = Field(min_length=1, max_length=64)
    challenge: str = Field(min_length=1, max_length=64)
    expires_at: str


async def negotiate_gpu_epoch(clientset, *, opt_in=None) -> str | None:
    """Return this process's confirmed epoch, never the startup challenge.

    No requests for ordinary Workers. The review opt-in is an explicit local
    process setting, not a remotely supplied Worker config or startup body.
    """
    if opt_in is None:
        opt_in = os.environ.get(_WORKER_REVIEW_ENV) == "1"
    if opt_in is not True:
        return None
    client = clientset.http_client.get_async_httpx_client()
    try:
        response = await client.post(EPOCH_REVIEW_PREFIX + "/begin", follow_redirects=False)
        if response.status_code != 200:
            raise ValueError
        offer = PendingEpoch.model_validate(response.json())
        response = await client.post(
            EPOCH_REVIEW_PREFIX + "/confirm",
            json={"epoch": offer.epoch, "challenge": offer.challenge},
            follow_redirects=False,
        )
        if response.status_code != 200:
            raise ValueError
        confirmation = response.json()
        if (
            not isinstance(confirmation, dict)
            or set(confirmation) != {"confirmed"}
            or confirmation["confirmed"] is not True
        ):
            raise ValueError
    except Exception:
        # The reply and errors must not expose the one-time Worker proof.
        raise GPUWorkerEpochConfirmationError("Worker GPU epoch review confirmation failed") from None
    return offer.epoch
