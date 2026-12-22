"""Unwired protected managed-Docker adapter, with no socket or HTTP entry point.

The caller supplies the already approved typed scope and an authenticated
private deployer. The deployer must pin the real daemon/connection for the
scope and independently interpret exact Docker inspect state. This module
does not authenticate a network endpoint, enroll a Worker, submit a Server
receipt, release quota, or replace normal Worker runtime paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Protocol

from gpustack.worker.organization_gpu_runtime_journal import (
    RuntimeLaunchJournal,
    RuntimeScope,
)

_ID = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class RuntimeIdentity:
    daemon_id: str
    worker_id: int
    worker_principal_id: int
    worker_epoch: str


class ExactState(Enum):
    CREATED = "created"
    RUNNING = "running"
    PRESENT_OTHER = "present-other"
    NOT_FOUND = "not-found"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ExactInspection:
    state: ExactState
    object_id: str
    scope: RuntimeScope | None


class PinnedManagedDocker(Protocol):
    """Trusted, privately bound capability, not a public container driver.

    Each operation must stay pinned to the same authenticated private runtime.
    An exact NotFound is only a real daemon negative on the requested full ID;
    no conversion of auth errors, timeouts, listing results, or names to absence.
    inspect must derive the plan/placement from actual canonical runtime fields,
    not accept a caller label as authorization. create launches no process.
    """

    def identity(self) -> RuntimeIdentity: ...
    def create_only(self, scope: RuntimeScope) -> str: ...
    def inspect_exact(self, object_id: str) -> ExactInspection: ...
    def start_exact(self, object_id: str) -> None: ...


@dataclass(frozen=True)
class LocalAbsenceSnapshot:
    """Same-fence local observation only; not an authoritative Server receipt."""

    scope: RuntimeScope
    fence_id: str
    object_ids: tuple[str, ...]


def _exact_id(identifier):
    if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
        raise ValueError("An exact immutable Docker ID is required")
    return identifier


class ReviewedManagedDocker:
    """One approved role; no generic runtime fallback and no implicit enrollment."""

    def __init__(
        self, *, scope: RuntimeScope, journal: RuntimeLaunchJournal, docker: PinnedManagedDocker,
    ):
        scope.key()
        self._scope = scope
        self._journal = journal
        self._docker = docker
        self._expected = RuntimeIdentity(
            scope.daemon_id, scope.worker_id, scope.worker_principal_id, scope.worker_epoch,
        )

    def _require_identity(self):
        identity = self._docker.identity()
        if not isinstance(identity, RuntimeIdentity) or identity != self._expected:
            raise ValueError("Pinned daemon or authorized Worker epoch changed")

    def _inspect(self, object_id):
        _exact_id(object_id)
        self._require_identity()
        result = self._docker.inspect_exact(object_id)
        self._require_identity()
        if not isinstance(result, ExactInspection) or result.object_id != object_id:
            raise ValueError("Exact private Docker inspection did not match the object")
        return result

    def _require_present(self, object_id, state):
        observed = self._inspect(object_id)
        if observed.state != state or observed.scope != self._scope:
            raise ValueError("Current Docker object does not match approved plan and state")

    def create(self, *, attempt):
        self._require_identity()
        self._journal.begin_create(self._scope, attempt)
        self._require_identity()
        object_id = _exact_id(self._docker.create_only(self._scope))
        self._require_present(object_id, ExactState.CREATED)
        self._journal.record_created(self._scope, attempt, object_id)
        return object_id

    def start(self, *, attempt, object_id):
        self._require_present(object_id, ExactState.CREATED)
        self._journal.begin_start(self._scope, attempt, object_id)
        self._require_identity()
        self._docker.start_exact(object_id)
        self._require_present(object_id, ExactState.RUNNING)
        self._journal.record_started(self._scope, attempt, object_id)

    def freeze(self, *, fence_id):
        self._require_identity()
        self._journal.freeze(self._scope, fence_id)

    def observe_closed_absence(self, *, fence_id):
        """Only closed, complete, unchanged scope plus exact NotFound per ID.

        Must not be used unless the deployment has no writers outside the same
        local journal and the admitted daemon capability is genuinely pinned.
        Any contradictory or unknown inspection retains the reservation.
        """
        self._require_identity()
        inventory = self._journal.closed_inventory(self._scope, fence_id)
        if inventory is None:
            return None
        for object_id in inventory.object_ids:
            result = self._inspect(object_id)
            if result.state is not ExactState.NOT_FOUND or result.scope is not None:
                return None
        if inventory != self._journal.closed_inventory(self._scope, fence_id):
            return None
        self._require_identity()
        return LocalAbsenceSnapshot(self._scope, fence_id, inventory.object_ids)
