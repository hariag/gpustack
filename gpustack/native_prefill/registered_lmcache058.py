"""Container-local registration for the explicitly managed connector profile."""

from lmcache.integration.vllm.lmcache_mp_connector import LMCacheMPConnector
from lmcache.v1.transport.futures import DeviceMessagingFuture

from gpustack.native_prefill.lmcache058_hooks import (
    guard_lookup,
    mount_scheduler,
    mount_worker,
)
from gpustack.native_prefill.vllm033_owner import require_versions


_context = None


def register_local_connector(control, binding):
    """Call inside each explicitly initialized native process; no public API."""
    require_versions()
    from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory

    global _context
    if _context is not None or control.binding != binding:
        raise RuntimeError(
            "one trusted native engine per connector process is required"
        )
    _context = control, binding
    KVConnectorFactory.register_connector(
        "GPUStackNativeOwnerV1", __name__, "RegisteredLMCacheOwner"
    )


class RegisteredLMCacheOwner(LMCacheMPConnector):
    def _context(self):
        if _context is None:
            raise RuntimeError("native owner control was not installed at launch")
        return _context

    def get_num_new_matched_tokens(self, request, num_computed_tokens):
        control, _ = self._context()
        if not getattr(self, "_owner_scheduler_installed", False):
            mount_scheduler(self.scheduler_adapter, control)
            self._owner_scheduler_installed = True
        if not guard_lookup(request, num_computed_tokens, control):
            return None, False
        return super().get_num_new_matched_tokens(request, num_computed_tokens)

    def _get_or_create_request_tracker(self, request):
        tracker = super()._get_or_create_request_tracker(request)
        control, _ = self._context()
        metadata = control.tracker_metadata(request.request_id)
        if metadata:
            tracker.request_configs = {**(tracker.request_configs or {}), **metadata}
        return tracker

    def request_finished(self, request, block_ids):
        control, _ = self._context()
        control.release_unclaimed(request.request_id, self.scheduler_adapter)
        result = super().request_finished(request, block_ids)
        control.finished(request.request_id)
        return result

    def start_load_kv(self, *args, **kwargs):
        if not getattr(self, "_owner_worker_installed", False):
            control, binding = self._context()
            mount_worker(self.worker_adapter, control, binding, DeviceMessagingFuture)
            self._owner_worker_installed = True
        return super().start_load_kv(*args, **kwargs)
