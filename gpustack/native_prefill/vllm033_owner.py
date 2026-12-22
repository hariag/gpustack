"""Exact vLLM 0.33 admission adapter; requires a trusted engine control bridge."""

from dataclasses import dataclass
from importlib.metadata import version
from typing import Protocol
from uuid import uuid4

from gpustack.prefill_owner_runtime import (
    NativePin,
    NativePrefill,
    NativeReadback,
    OwnerRuntimeError,
)


CLAIM_KEY = "dot.prefill_capability.v1"


def require_versions():
    if version("vllm") != "0.33.0" or version("lmcache") != "0.5.8":
        raise RuntimeError(
            "native Prefill owner requires vLLM 0.33.0 and LMCache 0.5.8"
        )


class NativeControl(Protocol):
    async def enroll(self, attempt, capability, token_ids): ...
    async def await_pin(
        self, attempt, capability, collector_native_id
    ) -> NativePin | None: ...
    async def claim(self, attempt, capability, collector_native_id): ...
    async def readbacks(
        self, attempt, collector_native_id
    ) -> tuple[NativeReadback, ...]: ...
    async def fence(self, attempt, capability) -> str | None: ...
    async def released(self, attempt, capability): ...


@dataclass
class Pending:
    capability: str
    external_abort_alias: str
    collector: object | None = None
    resumed: bool = False


class VLLM033Owner:
    def __init__(self, engine, native_control: NativeControl, sampling_factory):
        # The operator must construct this only inside the explicitly managed
        # Engine API process and with the registered matching connector control.
        self.engine = engine
        self.control = native_control
        self.sampling_factory = sampling_factory
        self.pending: dict[str, Pending] = {}

    @classmethod
    def create(cls, engine, native_control: NativeControl):
        require_versions()
        from vllm import SamplingParams
        from vllm.sampling_params import RequestOutputKind

        def sampling(capability):
            return SamplingParams(
                max_tokens=1,
                n=1,
                temperature=0,
                output_kind=RequestOutputKind.FINAL_ONLY,
                extra_args={
                    "kv_transfer_params": {
                        CLAIM_KEY: capability,
                        "do_remote_decode": True,
                        "do_remote_prefill": False,
                    }
                },
            )

        return cls(engine, native_control, sampling)

    async def hold(self, attempt, token_ids, max_tokens):
        if attempt in self.pending or not token_ids or max_tokens < 1:
            raise OwnerRuntimeError("invalid private engine admission")
        # External alias is private server-generated and ONLY used to abort a
        # partially submitted request. It never proves cache identity.
        state = Pending(uuid4().hex, "managed-prefill-" + uuid4().hex)
        self.pending[attempt] = state
        await self.control.enroll(attempt, state.capability, token_ids)
        collector = await self.engine.add_request(
            state.external_abort_alias,
            {"prompt_token_ids": list(token_ids)},
            self.sampling_factory(state.capability),
        )
        state.collector = collector
        native = collector.request_id  # AsyncLLM v0.33 assigned internal ID.
        pin = await self.control.await_pin(attempt, state.capability, native)
        if pin is not None and pin.native_id != native:
            raise OwnerRuntimeError(
                "scheduler ID differs from retained output collector"
            )
        return pin

    async def resume(self, attempt, native_id):
        state = self.pending[attempt]
        if (
            state.resumed
            or state.collector is None
            or state.collector.request_id != native_id
        ):
            raise OwnerRuntimeError("cannot claim another native request")
        state.resumed = True
        await self.control.claim(attempt, state.capability, native_id)
        output = await state.collector.get()
        transfer = output.kv_transfer_params
        if (
            not output.finished
            or not isinstance(transfer, dict)
            or transfer.get("remote_request_id") != native_id
        ):
            raise OwnerRuntimeError(
                "native Prefill did not return its exact NIXL handoff"
            )
        readbacks = await self.control.readbacks(attempt, native_id)
        return NativePrefill(readbacks, transfer)

    async def abort(self, attempt):
        state = self.pending.get(attempt)
        if state is None:
            return
        # Fence before aborting engine work, include submitted-but-not-attached.
        observed_id = await self.control.fence(attempt, state.capability)
        native = (
            state.collector.request_id if state.collector is not None else observed_id
        )
        await self.engine.abort(
            native or state.external_abort_alias, internal=native is not None
        )
        await self.control.released(attempt, state.capability)
        # Keep the provision until the authenticated engine cleanup confirms it.
        self.pending.pop(attempt, None)
