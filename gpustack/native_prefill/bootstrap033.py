"""Pinned vLLM 0.33 spawn handoff for an explicitly managed local deployment."""

from contextlib import contextmanager
from multiprocessing.context import SpawnProcess
from threading import Lock

from gpustack.native_prefill.private_ipc import PrivateBroker, PrivateRole
from gpustack.native_prefill.vllm033_owner import VLLM033Owner, require_versions


_INSTALL_LOCK = Lock()


class OwnedSpawnProcess(SpawnProcess):
    def __init__(self, *args, peers, **kwargs):
        super().__init__(*args, **kwargs)
        self._owner_peers = peers

    def start(self):
        try:
            return super().start()
        finally:
            # Spawn has serialized exactly the tagged handles. Preserve normal
            # EOF behavior by releasing this parent's duplicate immediately.
            for peer in self._owner_peers:
                peer.close()
            self._owner_peers = ()


class _BootstrapContext:
    def __init__(
        self,
        real_context,
        stage,
        binding,
        owner_config,
        core_peer=None,
        rank_peers=None,
    ):
        if real_context.get_start_method() != "spawn":
            raise RuntimeError("native owner profile requires vLLM spawn mode")
        self.context = real_context
        self.stage = stage
        self.binding = binding
        self.owner_config = owner_config
        self.core_peer = core_peer
        self.rank_peers = dict(rank_peers or {})
        self.core_process = None

    def __getattr__(self, attr):
        return getattr(self.context, attr)

    def Process(
        self, group=None, target=None, name=None, args=(), kwargs=None, *, daemon=None
    ):
        from vllm.v1.engine.core import EngineCoreProc
        from vllm.v1.executor.multiproc_executor import WorkerProc

        kwargs = kwargs or {}
        if kwargs.get("vllm_config") is not self.owner_config:
            return self.context.Process(
                group, target, name, args, kwargs, daemon=daemon
            )
        if self.stage == "frontend" and target is EngineCoreProc.run_engine_core:
            if (
                self.core_peer is None
                or kwargs.get("dp_rank") != 0
                or kwargs.get("local_dp_rank") != 0
            ):
                raise RuntimeError("only one managed EngineCore is supported")
            core, self.core_peer = self.core_peer, None
            ranks, self.rank_peers = self.rank_peers, {}
            peers = (core, *ranks.values())
            self.core_process = OwnedSpawnProcess(
                group,
                _enter_scheduler,
                name,
                (self.binding, core, ranks, args, kwargs),
                {},
                daemon=daemon,
                peers=peers,
            )
            return self.core_process
        if self.stage == "scheduler" and target is WorkerProc.worker_main:
            rank = kwargs.get("rank")
            if type(rank) is not int or rank not in self.rank_peers:
                raise RuntimeError("unexpected or duplicate native Worker rank")
            peer = self.rank_peers.pop(rank)
            return OwnedSpawnProcess(
                group,
                _enter_rank,
                name,
                (self.binding, rank, peer, args, kwargs),
                {},
                daemon=daemon,
                peers=(peer,),
            )
        return self.context.Process(group, target, name, args, kwargs, daemon=daemon)


@contextmanager
def _scoped_context(module, context):
    # Scope covers isolated managed construction, not the stock process.
    # Reject concurrent boot scopes rather than wiring unrelated engines.
    if not _INSTALL_LOCK.acquire(blocking=False):
        raise RuntimeError("overlapping native bootstrap")
    original = module.get_mp_context
    module.get_mp_context = lambda: context
    try:
        yield
    finally:
        module.get_mp_context = original
        _INSTALL_LOCK.release()


def _enter_scheduler(binding, peer, ranks, args, kwargs):
    from vllm.v1.engine.core import EngineCoreProc
    from vllm.v1.executor import multiproc_executor
    from gpustack.native_prefill.registered_lmcache058 import register_local_connector

    role = PrivateRole(peer, binding, role="scheduler")
    context = None
    try:
        register_local_connector(role, binding)
        context = _BootstrapContext(
            multiproc_executor.get_mp_context(),
            "scheduler",
            binding,
            kwargs["vllm_config"],
            rank_peers=ranks,
        )
        with _scoped_context(multiproc_executor, context):
            return EngineCoreProc.run_engine_core(*args, **kwargs)
    finally:
        for unused in (ranks if context is None else context.rank_peers).values():
            unused.close()
        role.close()


def _enter_rank(binding, rank, peer, args, kwargs):
    from vllm.v1.executor.multiproc_executor import WorkerProc
    from gpustack.native_prefill.registered_lmcache058 import register_local_connector

    role = PrivateRole(peer, binding, role="rank", rank=rank)
    try:
        register_local_connector(role, binding)
        return WorkerProc.worker_main(*args, **kwargs)
    finally:
        role.close()


class ManagedEngineBootstrap:
    def __init__(self, binding, *, boot_timeout=60):
        self.binding = binding
        self.boot_timeout = boot_timeout
        self.broker = PrivateBroker(binding)
        self.frontend_peer = self.broker.role_peer("frontend")
        self.scheduler_peer = self.broker.role_peer("scheduler")
        self.rank_peers = {
            i: self.broker.role_peer("rank", i) for i in range(binding.ranks)
        }
        self.frontend = None
        self.engine = None
        self._context = None
        self._closed = False

    def build(self, vllm_config, construct):
        """Construct one managed AsyncLLM using the supplied trusted code.

        construct must synchronously build the engine (as from_vllm_config
        does). This is not a general multi-engine process-wide patch.
        """
        from vllm.v1.engine import utils
        from vllm.v1.executor.multiproc_executor import MultiprocExecutor
        from vllm.v1.executor.abstract import Executor
        from gpustack.native_prefill.registered_lmcache058 import (
            register_local_connector,
        )

        require_versions()
        parallel = vllm_config.parallel_config
        if (
            self.frontend is not None
            or self._closed
            or parallel.nnodes != 1
            or parallel.data_parallel_size != 1
            or parallel.world_size != self.binding.ranks
            or Executor.get_class(vllm_config) is not MultiprocExecutor
        ):
            raise RuntimeError("unsupported managed native spawn topology")
        real = utils.get_mp_context()
        context = _BootstrapContext(
            real,
            "frontend",
            self.binding,
            vllm_config,
            core_peer=self.scheduler_peer,
            rank_peers=self.rank_peers,
        )
        self._context = context
        try:
            self.broker.start()
            self.frontend = PrivateRole(
                self.frontend_peer, self.binding, role="frontend"
            )
            register_local_connector(self.frontend, self.binding)
            with _scoped_context(utils, context):
                self.engine = construct(vllm_config)
            if context.core_peer is not None:
                raise RuntimeError("managed EngineCore spawn was not observed")
            self.broker.wait_ready(self.boot_timeout)
            return VLLM033Owner.create(self.engine, self.frontend)
        except BaseException:
            self.close()
            raise

    def close(self):
        if not self._closed:
            self._closed = True
            try:
                if self.engine is not None:
                    self.engine.shutdown(timeout=5)
            finally:
                process = self._context.core_process if self._context else None
                if (
                    process is not None
                    and process.pid is not None
                    and process.is_alive()
                ):
                    process.terminate()
                    process.join(timeout=5)
                    if process.is_alive():
                        process.kill()
                        process.join(timeout=5)
                self.frontend_peer.close()
                self.scheduler_peer.close()
                for peer in self.rank_peers.values():
                    peer.close()
                self.broker.close()
