"""Actual pinned vLLM spawn entry smoke; intentionally stops before GPU setup."""

import multiprocessing
import os
from types import SimpleNamespace


class StopBeforeModelInit(RuntimeError):
    pass


class NoDeviceConfig:
    """Use official process constructors, stop stock entry before any model init."""

    shutdown_timeout = 5
    parallel_config = SimpleNamespace(
        distributed_executor_backend="mp",
        data_parallel_size=1,
        world_size=2,
        nnodes=1,
        numa_bind=False,
        assigned_physical_gpu_ids=None,
    )

    def __init__(self, pipe, stop):
        self.pipe = pipe
        self.stop = stop

    @property
    def logging_config(self):
        # This is accessed first by the two actual pinned engine entry targets.
        from gpustack.native_prefill import registered_lmcache058 as connector
        from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory

        actor, _ = connector._context
        assert "GPUStackNativeOwnerV1" in KVConnectorFactory._registry
        logical_process = multiprocessing.current_process().name
        if logical_process.startswith("VllmWorker-"):
            expected = int(logical_process.rsplit("-", 1)[1])
            assert (actor.role, actor.rank) == ("rank", expected)
            self.pipe.send(("rank", expected, os.getpid()))
            assert self.stop.wait(35)
            raise StopBeforeModelInit("EXPECTED_OFFLINE_RANK_STOP")
        if logical_process == "EngineCore":
            from vllm.v1.executor.multiproc_executor import WorkerProc, get_mp_context

            assert (actor.role, actor.rank) == ("scheduler", None)
            self.pipe.send(("scheduler", None, os.getpid()))
            ctx = get_mp_context()
            lock = ctx.Lock()
            handles = []
            try:
                for rank in range(2):
                    handles.append(
                        WorkerProc.make_worker_process(
                            self,
                            local_rank=rank,
                            rank=rank,
                            distributed_init_method="",
                            input_shm_handle=None,
                            shared_worker_lock=lock,
                            is_driver_worker=rank == 0,
                        )
                    )
                for handle in handles:
                    handle.proc.join(20)
                    assert handle.proc.exitcode == 1, handle.proc.exitcode
            finally:
                for handle in handles:
                    if handle.proc.is_alive():
                        handle.proc.terminate()
                        handle.proc.join(3)
                    handle.ready_pipe.close()
                    handle.death_writer.close()
            self.pipe.send(("official-entry-smoke-complete", None, os.getpid()))
            raise StopBeforeModelInit("EXPECTED_OFFLINE_ENGINE_STOP")
        return None


def main():
    from gpustack.native_prefill.bootstrap033 import (
        ManagedEngineBootstrap,
        OwnedSpawnProcess,
    )
    from gpustack.prefill_owner_runtime import Binding
    from vllm.v1.engine import utils
    from vllm.v1.executor.multiproc_executor import MultiprocExecutor

    assert utils.get_mp_context().get_start_method() == "spawn"
    reader, writer = multiprocessing.get_context("spawn").Pipe(duplex=False)
    bootstrap = ManagedEngineBootstrap(
        Binding(1, 2, 3, 0, 9, 10, "group", "spec", "epoch", 2)
    )

    def construct(config):
        from vllm.v1.engine.core import EngineCoreProc

        unrelated = utils.get_mp_context().Process(
            target=EngineCoreProc.run_engine_core,
            kwargs={"vllm_config": object()},
        )
        assert not isinstance(unrelated, OwnedSpawnProcess)
        return utils.CoreEngineProcManager(
            local_engine_count=1,
            start_index=0,
            local_start_index=0,
            vllm_config=config,
            local_client=True,
            handshake_address="",
            executor_class=MultiprocExecutor,
            log_stats=False,
        )

    try:
        physical = multiprocessing.get_context("spawn")
        stop = physical.Event()
        owner = bootstrap.build(NoDeviceConfig(writer, stop), construct)
        assert owner.control.role == "frontend"
        messages = []
        for _ in range(3):
            assert reader.poll(35), messages
            messages.append(reader.recv())
        assert bootstrap.frontend.call("enroll", "cpu-probe", "cpu-cap", [1]) is None
        stop.set()
        assert reader.poll(35), messages
        messages.append(reader.recv())
        assert {(role, rank) for role, rank, _ in messages} == {
            ("scheduler", None),
            ("rank", 0),
            ("rank", 1),
            ("official-entry-smoke-complete", None),
        }
        pids = {pid for _, _, pid in messages}
        assert os.getpid() not in pids and len(pids) == 3
        print("ACTUAL_VLLM033_SPAWN_DESCRIPTOR_HANDOFF_OK", sorted(pids), flush=True)
    finally:
        bootstrap.close()
        reader.close()
        writer.close()


if __name__ == "__main__":
    main()
