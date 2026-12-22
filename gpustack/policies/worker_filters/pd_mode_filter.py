import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Set, Tuple

from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.models import Model
from gpustack.schemas.workers import Worker, WorkerStateEnum
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_review_policy import get_bw150_review_policy
from gpustack.server.pd.mode_catalog import get_pd_mode

logger = logging.getLogger(__name__)


def required_vendors(model: Model) -> Optional[Set[str]]:
    """Which accelerator vendors may host this model's PD group.

    Two independent sources, and the group has to satisfy both:

    - the **recipe's** declaration (``gpu_filters.vendor``) -- what the
      connector can talk to at all;
    - the **group's** explicit ``disaggregation.vendor`` -- the partition a
      user picked in a mixed cluster, which is a placement constraint rather
      than a preference, since a PD group cannot span vendors.

    None means unconstrained, and that is the state ``custom`` is in by
    design: it injects nothing, so it must stay runnable on every
    accelerator. An unsupported engine × accelerator pair means "no built-in
    recipe", never "no PD".
    """
    disaggregation = getattr(model, "disaggregation", None)
    if not disaggregation:
        return None

    mode_name = disaggregation.mode.value
    mode = get_pd_mode(mode_name)
    from_recipe = (
        {v.lower() for v in mode.gpu_filters.vendor}
        if mode is not None and mode.gpu_filters and mode.gpu_filters.vendor
        else None
    )
    chosen = getattr(disaggregation, "vendor", None)
    from_group = {chosen.lower()} if chosen else None

    if from_recipe is None:
        return from_group
    if from_group is None:
        return from_recipe
    # Both present: the group's choice narrows the recipe, never widens it.
    # An empty intersection is a contradiction the request-time check already
    # refuses; keeping it empty here makes the scheduler agree rather than
    # quietly fall back to the recipe's wider set.
    return from_recipe & from_group


def worker_vendors(worker: Worker) -> Set[str]:
    """Accelerator manufacturer slugs this worker reports.

    Empty when the worker has not reported devices yet -- absence of evidence,
    not evidence of a mismatch. Callers decide what to do with that.
    """
    devices = (worker.status and worker.status.gpu_devices) or []
    return {(device.vendor or "").lower() for device in devices if device.vendor}


def _native_bw150_worker_ready(worker: Worker, now: datetime) -> bool:
    """Prune here; the native reservation still verifies the generation in DB."""
    status = worker.status
    inventory = status.native_bw150_inventory if status else None
    if (
        worker.state != WorkerStateEnum.READY
        or worker.deleted_at is not None
        or inventory is None
        or not worker.worker_uuid
        or inventory.worker_id != worker.id
        or inventory.worker_uuid != worker.worker_uuid
        or inventory.server_generation is None
        or inventory.server_sequence is None
        or inventory.server_received_at is None
        or status.native_inventory_received_at != inventory.server_received_at
        or not timedelta(0)
        <= now - inventory.server_received_at
        <= timedelta(minutes=5)
        or not timedelta(seconds=-30)
        <= now - inventory.collected_at
        <= timedelta(minutes=5)
    ):
        return False
    devices = status.gpu_devices or []
    # Until there is a per-accelerator native group solver this internal
    # profile only considers homogeneous BW150 hosts, not a mixed Worker
    # on which the ordinary solver might choose another accelerator.
    if len(devices) < 2 or any(
        d.vendor != "hygon" or d.name != "BW150" or d.type != "dtk" for d in devices
    ):
        return False
    observed = {(d.index, d.uuid, d.device_index) for d in devices}
    attested = {(d.gpu_index, d.gpu_uuid, d.device_index) for d in inventory.devices}
    return len(observed) == len(devices) == len(attested) and observed == attested


class PDModeRuntimeFilter:
    """Keep only workers whose accelerator matches the pd mode's declaration.

    A recipe like `vllm-ascend-mooncake` injects an Ascend-only connector plus
    HCCL variables, and the three NVIDIA recipes inject connectors no AMD
    runtime can read. Nothing else enforces this -- the catalog loader only
    asserts `backends` -- and a mismatch surfaces as an engine that starts and
    then fails inside the connector, which is far harder to read than an empty
    candidate list.

    `custom` is never narrowed. It declares no `gpu_filters`, so
    `required_vendors` returns None and this filter is a no-op: an
    unsupported engine × accelerator pair means "no built-in recipe", never
    "no PD".
    """

    def __init__(self, model: Model):
        self._model = model
        self._wanted = required_vendors(model)
        disaggregation = getattr(model, "disaggregation", None)
        self._staged = getattr(disaggregation, "deeplink_staged_profile", None)

    async def filter(self, workers: List[Worker]) -> Tuple[List[Worker], List[str]]:
        if isinstance(self._staged, DeepLinkBW150LocalPD):
            # The private attested launch path does not run the exported
            # NVIDIA recipe. The public resolver remains review-only.
            try:
                policy = get_bw150_review_policy(profile_digest(self._staged))
            except DeepLinkArtifactMismatch:
                return [], ["No Workers: native BW150 review policy unavailable."]
            if (
                self._model.disaggregation.mode.value != "vllm-nixl"
                or policy.artifact.base_manifest != self._staged.prefill.image
                or policy.artifact.model_tree_v1_digest is None
            ):
                return [], ["No Workers: native BW150 launch artifact not reviewed."]
            now = datetime.now(timezone.utc)
            candidates = [w for w in workers if _native_bw150_worker_ready(w, now)]
            if len(candidates) == len(workers):
                return candidates, []
            return candidates, [
                f"Matched {len(candidates)}/{len(workers)} Workers with current, "
                "server-attested native Hygon BW150 inventory."
            ]

        if self._wanted is None:
            return workers, []

        wanted = self._wanted
        candidates = [worker for worker in workers if worker_vendors(worker) & wanted]

        messages = []
        if len(candidates) != len(workers):
            messages = [
                f"Matched {len(candidates)}/{len(workers)} workers by "
                f"{'/'.join(sorted(wanted)) or 'no'} accelerator, required by "
                f"pd mode {self._model.disaggregation.mode}."
            ]
        return candidates, messages


class DynamoDiscoveryFilter:
    """Exclude Workers that report invalid Dynamo startup settings."""

    async def filter(self, workers: List[Worker]) -> Tuple[List[Worker], List[str]]:
        from gpustack.utils.dynamo import dynamo_worker_config_available

        candidates = [w for w in workers if dynamo_worker_config_available(w)]
        if len(candidates) == len(workers):
            return candidates, []
        return candidates, [
            f"Matched {len(candidates)}/{len(workers)} Workers with usable "
            "Dynamo discovery settings. Check etcd endpoints, namespace and service ports."
        ]
