"""Registers only when explicitly selected as a lab vLLM external connector."""

from dataclasses import asdict
import json
from pathlib import Path
import os

from lmcache.v1.transport.futures import DeviceMessagingFuture

from dot_lease_probe import OWNER, LeaseProbeConnector, epoch
from dot_retrieve_receipt import Claim, KEY, install


class LeaseReceiptConnector(LeaseProbeConnector):
    def start_load_kv(self, *args, **kwargs):
        if not getattr(self, "_dot_receipt_installed", False):
            directory = os.environ.get("DOT_RETRIEVE_RECEIPT_DIRECTORY")
            if directory:
                install(
                    self.worker_adapter, DeviceMessagingFuture, directory, OWNER, epoch
                )
            self._dot_receipt_installed = True
        return super().start_load_kv(*args, **kwargs)

    def update_state_after_alloc(self, request, blocks, num_external_tokens):
        out = super().update_state_after_alloc(request, blocks, num_external_tokens)
        directory = os.environ.get("DOT_RETRIEVE_RECEIPT_DIRECTORY")
        state = getattr(self, "_probes", {}).get(request.request_id)
        if (
            directory
            and state
            and state.get("claimed")
            and not state.get("receipt_admitted")
        ):
            # The supervisor writes this private registration only after
            # inspecting native pin evidence and before granting admission.
            registration = Path(directory) / (
                state["tag"] + "." + OWNER + ".claim.json"
            )
            claim = Claim(**json.loads(registration.read_text()))
            if (
                claim.native_id != request.request_id
                or claim.owner != OWNER
                or claim.epoch != epoch()
                or claim.tokens != state["hit"]
                or claim.tokens != num_external_tokens
            ):
                raise ValueError("allocation differs from private lab claim")
            tracker = self.request_trackers[request.request_id]
            tracker.request_configs = {
                **(tracker.request_configs or {}),
                KEY: asdict(claim),
            }
            state["receipt_admitted"] = True
            self._receipt(
                state["tag"],
                "guarded_admitted",
                request.request_id,
                num_external_tokens,
                claim.epoch,
            )
        return out
