import asyncio
from collections import defaultdict
import logging
from typing import Dict, List

from sqlalchemy.orm import load_only

from tokenflash import envs
from tokenflash.schemas.models import Model, ModelInstance
from tokenflash.schemas.workers import Worker, WorkerStateEnum
from tokenflash.server.db import async_session

from tokenflash.server.services import ModelInstanceService
from tokenflash.utils.model_instance_workers import (
    get_model_instance_worker_match,
    has_model_instance_stop_barrier,
)
from tokenflash.utils.network import is_heartbeat_offline

logger = logging.getLogger(__name__)


class WorkerInstanceCleaner:
    """
    Periodically remove legacy instances on offline workers.
    """

    def __init__(self, interval=30):
        """
        :param interval: loop interval in seconds
        """
        self._interval = interval

    async def start(self):
        while True:
            await asyncio.sleep(self._interval)
            try:
                await self._cleanup_offline_worker_instances()
            except Exception as e:
                logger.error(f"Failed to cleanup worker instances: {e}")

    @staticmethod
    def _offline_workers(workers: List[Worker]) -> Dict[str, dict]:
        """Workers that are ready to be rescheduled off, keyed by name."""
        offline_workers = {}
        for worker in workers:
            if worker.state == WorkerStateEnum.NOT_READY and (
                not worker.maintenance or not worker.maintenance.enabled
            ):
                offline, last_heartbeat_str = is_heartbeat_offline(
                    worker,
                    envs.MODEL_INSTANCE_RESCHEDULE_GRACE_PERIOD,
                )
                if offline:
                    offline_workers[worker.name] = {
                        "id": worker.id,
                        "cluster_id": worker.cluster_id,
                        "last_heartbeat_str": last_heartbeat_str,
                    }
        return offline_workers

    @staticmethod
    async def _eligible_instances(session, instances: List[ModelInstance]):
        managed_instances = [
            instance
            for instance in instances
            if has_model_instance_stop_barrier(instance)
        ]
        migrate_models: Dict[int, object] = {}
        if managed_instances:
            model_ids = {
                inst.model_id
                for inst in managed_instances
                if getattr(inst, "model_id", None) is not None
            }
            if model_ids:
                models = await Model.all_by_ids(session, sorted(model_ids))
                for model in models:
                    fp = getattr(model, "failover_policy", None)
                    if fp is not None and getattr(
                        fp, "migrate_managed_workloads", False
                    ):
                        migrate_models[model.id] = fp
        return [
            instance
            for instance in instances
            if not has_model_instance_stop_barrier(instance)
            or getattr(instance, "model_id", None) in migrate_models
        ], migrate_models

    async def _cleanup_offline_worker_instances(self):
        """
        Retain managed assignments unless failover_policy enables migration.
        """
        async with async_session() as session:
            workers = await Worker.all_by_fields(
                session,
                fields={"state": WorkerStateEnum.NOT_READY},
                options=[
                    load_only(
                        Worker.id,
                        Worker.name,
                        Worker.cluster_id,
                        Worker.state,
                        Worker.heartbeat_time,
                        Worker.maintenance,
                    )
                ],
            )
            if not workers:
                return

            offline_workers = self._offline_workers(workers)
            worker_by_name = {w.name: w for w in workers}

            if not offline_workers:
                return

            cluster_ids = {
                w["cluster_id"] for w in offline_workers.values() if w["cluster_id"]
            }
            if cluster_ids:
                instances = await ModelInstance.all_by_fields(
                    session,
                    extra_conditions=[ModelInstance.cluster_id.in_(cluster_ids)],
                )
            else:
                instances = await ModelInstance.all(session)
            if not instances:
                return

            instances_to_delete = []
            impacted_instances_by_worker = defaultdict(list)
            eligible_instances, migrate_models = await self._eligible_instances(
                session, instances
            )
            for instance in eligible_instances:
                fp = migrate_models.get(getattr(instance, "model_id", None))
                custom_grace = (
                    getattr(fp, "grace_period_seconds", None)
                    if fp is not None
                    else None
                )
                impacted_worker_names = []
                for worker_name, worker_info in offline_workers.items():
                    match = get_model_instance_worker_match(
                        instance,
                        worker_name=worker_name,
                        worker_id=worker_info["id"],
                    )
                    if not match.matched:
                        continue
                    if custom_grace is not None:
                        w_obj = worker_by_name.get(worker_name)
                        if w_obj is not None:
                            is_off, _ = is_heartbeat_offline(w_obj, custom_grace)
                            if not is_off:
                                continue
                    impacted_worker_names.append(worker_name)
                if not impacted_worker_names:
                    continue

                instances_to_delete.append(instance)
                for worker_name in impacted_worker_names:
                    impacted_instances_by_worker[worker_name].append(instance.name)

            if not instances_to_delete:
                return

            await ModelInstanceService(session).batch_delete(instances_to_delete)

            reschedule_minutes = envs.MODEL_INSTANCE_RESCHEDULE_GRACE_PERIOD / 60
            for worker_name, instance_names in impacted_instances_by_worker.items():
                last_heartbeat_str = offline_workers[worker_name]["last_heartbeat_str"]
                logger.info(
                    f"Worker {worker_name} is in NOT_READY state for more than "
                    f"{reschedule_minutes:.1f} minutes (last heartbeat at {last_heartbeat_str}) "
                    "and is not in maintenance mode. "
                    f"The following instances {', '.join(instance_names)} have been deleted and will be automatically rescheduled on other available nodes."
                )
