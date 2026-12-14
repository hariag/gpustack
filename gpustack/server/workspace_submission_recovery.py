"""Trusted, default-closed pilot for a durable browser submission reference.

No route registration, credentials for a browser, response replay, or billing.
The embedding must provide the real current session and canonical authorization.
"""

import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from uuid import UUID, uuid4

from gpustack.api.workspace_terminal_receipt import PilotAttempt
from gpustack.server.workspace_usage_bridge import WorkspaceUsageNotAdmitted
from gpustack.server.workspace_usage_journal import (
    WorkspaceUsageJournal,
    _positive_id,
    _uuid,
)


def _deny():
    return WorkspaceUsageNotAdmitted("workspace submission unavailable")


@dataclass(frozen=True)
class SubmissionScope:
    realm: UUID
    actor: int
    consumer: int

    def __post_init__(self):
        if not (
            _uuid(self.realm)
            and _positive_id(self.actor)
            and _positive_id(self.consumer)
        ):
            raise _deny()

    @property
    def key(self):
        return str(self.realm), self.actor, self.consumer


@dataclass(frozen=True)
class SubmissionRoute:
    scope: SubmissionScope
    route: int
    route_owner: int
    model_id: str
    contract: str

    def __post_init__(self):
        if not (
            type(self.scope) is SubmissionScope
            and _positive_id(self.route)
            and _positive_id(self.route_owner)
            and type(self.model_id) is str
            and 0 < len(self.model_id) <= 255
            and self.model_id.strip() == self.model_id
            and not any(ord(c) < 32 or ord(c) == 127 for c in self.model_id)
            and type(self.contract) is str
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", self.contract)
        ):
            raise _deny()


class SubmissionStatus(str, Enum):
    EXECUTION_UNCONFIRMED = "execution_unconfirmed"
    ENGINE_CONFIRMED = "engine_confirmed"


@dataclass(frozen=True)
class _Snapshot:
    route: SubmissionRoute
    admit_until: int
    status: SubmissionStatus


class WorkspaceSubmissionJournal(WorkspaceUsageJournal):
    """Access only a provisioned disposable PostgreSQL schema."""

    def prepare_submission(self, route: SubmissionRoute) -> UUID:
        key = uuid4()

        def write(cursor):
            # A deployment has one allowance per actor/consumer window, including
            # across issuer processes. A hash collision only serializes writers.
            cursor.execute(
                "SELECT pg_catalog.pg_advisory_xact_lock("
                "pg_catalog.hashtextextended(%s, 38517))",
                (":".join(map(str, route.scope.key)),),
            )
            cursor.execute(
                "SELECT count(*) FROM workspace_usage_pilot.submission "
                "WHERE realm=%s AND actor=%s AND consumer=%s "
                "AND issued_at > CURRENT_TIMESTAMP - INTERVAL '5 minutes'",
                route.scope.key,
            )
            if cursor.fetchone()[0] >= 24:
                raise _deny()
            cursor.execute(
                "INSERT INTO workspace_usage_pilot.submission "
                "(realm,actor,consumer,operation_key,route,route_owner,"
                "model_id,invocation_contract) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)"
                " RETURNING operation_key",
                (
                    *route.scope.key,
                    str(key),
                    route.route,
                    route.route_owner,
                    route.model_id,
                    route.contract,
                ),
            )
            if str(cursor.fetchone()[0]) != str(key):
                raise _deny()
            return key

        return self._transaction(write)

    def submission_snapshot(self, scope, key, for_dispatch=False):
        if type(scope) is not SubmissionScope or not _uuid(key):
            raise _deny()

        def read(cursor):
            cursor.execute(
                """
                SELECT s.route,s.route_owner,s.model_id,s.invocation_contract,
                       floor(extract(epoch FROM s.admit_until))::bigint,
                       e.attempt_id IS NOT NULL
                FROM workspace_usage_pilot.submission s
                LEFT JOIN workspace_usage_pilot.attempt a
                    USING (realm,actor,consumer,operation_key)
                LEFT JOIN workspace_usage_pilot.engine_terminal e
                    USING (realm,actor,consumer,operation_key,attempt_id)
                WHERE s.realm=%s AND s.actor=%s AND s.consumer=%s
                  AND s.operation_key=%s AND s.read_until > CURRENT_TIMESTAMP
                  AND (NOT %s OR s.admit_until > CURRENT_TIMESTAMP)
                  AND (a.attempt_id IS NULL
                    OR (a.route=s.route AND a.route_owner=s.route_owner))
                """,
                (*scope.key, str(key), for_dispatch),
            )
            row = cursor.fetchone()
            if row is None:
                raise _deny()
            route, owner, model, contract, until, confirmed = row
            return _Snapshot(
                SubmissionRoute(scope, route, owner, model, contract),
                until,
                (
                    SubmissionStatus.ENGINE_CONFIRMED
                    if confirmed is True
                    else SubmissionStatus.EXECUTION_UNCONFIRMED
                ),
            )

        return self._transaction(read)


class WorkspaceSubmissionReview:
    """Private adapter. The same bridge and journal must share one boundary.

    current_scope() must authenticate the active cookie and organization
    from the live request. visible(route) must verify current actor/org plus
    canonical route identity/owner/grant, without selecting or opening a worker.
    """

    def __init__(self, bridge, *, enabled=False):
        self._bridge = bridge
        self._enabled = enabled is True

    @property
    def available(self):
        return (
            self._enabled
            and self._bridge._enabled
            and isinstance(self._bridge._journal, WorkspaceSubmissionJournal)
        )

    def _require_open(self):
        if not self.available:
            raise _deny()

    def scope_for(self, actor, consumer):
        self._require_open()
        return SubmissionScope(self._bridge._realm, actor, consumer)

    def route_for(self, scope, route, model_id):
        self._require_open()
        return SubmissionRoute(
            scope, route.id, route.owner_principal_id, model_id, self._bridge._contract
        )

    async def route_for_dispatch(self, key, *, current_scope, visible):
        return (await self._snapshot(key, current_scope, visible, dispatch=True)).route

    async def _scope(self, current_scope):
        scope = await current_scope()
        if type(scope) is not SubmissionScope or scope.realm != self._bridge._realm:
            raise _deny()
        return scope

    async def _check_route(self, route, scope, current_scope, visible):
        if not (
            type(route) is SubmissionRoute
            and route.scope == scope
            and route.contract == self._bridge._contract
            and await visible(route) is True
            and await self._scope(current_scope) == scope
        ):
            raise _deny()

    async def prepare(self, route, *, current_scope, visible):
        """Mint a reference before sending the prompt; never contacts a worker."""
        self._require_open()
        scope = await self._scope(current_scope)
        await self._check_route(route, scope, current_scope, visible)
        key = await self._bridge._db(self._bridge._journal.prepare_submission, route)
        await self._check_route(route, scope, current_scope, visible)
        return key

    async def _snapshot(self, key, current_scope, visible, *, dispatch=False):
        self._require_open()
        scope = await self._scope(current_scope)
        if not _uuid(key):
            raise _deny()
        value = await self._bridge._db(
            self._bridge._journal.submission_snapshot, scope, key, dispatch
        )
        await self._check_route(value.route, scope, current_scope, visible)
        return value

    async def status(self, key, *, current_scope, visible) -> SubmissionStatus:
        """Expose a coarse authorized status only, never tokens or stream data."""
        return (await self._snapshot(key, current_scope, visible)).status

    async def prepare_response(
        self,
        key,
        *,
        current_scope,
        visible,
        vetted,
        model_id,
        engine_model,
        prompt,
        currently_authorized,
        stream_transport,
        timeout_seconds=None,
    ):
        """Redeem a trusted map entry, but let the original journal own admission."""
        value = await self._snapshot(key, current_scope, visible, dispatch=True)
        bridge = self._bridge
        route = value.route
        if type(model_id) is not str or model_id != route.model_id:
            raise _deny()
        attempt = PilotAttempt(key, uuid4(), vetted, engine_model)
        intent = bridge._intent(attempt, model_id, prompt)
        if not (
            intent.key == (*route.scope.key, str(key))
            and intent.route == route.route
            and intent.route_owner == route.route_owner
        ):
            raise _deny()
        expiry = min(value.admit_until, int(bridge._clock()) + 180)
        grant = bridge._grant_for_intent(intent, expiry)

        async def checked(candidate):
            if candidate is not attempt:
                return False
            await self._check_route(route, route.scope, current_scope, visible)
            if await currently_authorized(candidate) is not True:
                return False
            await self._check_route(route, route.scope, current_scope, visible)
            return True

        @asynccontextmanager
        async def open_before_expiry(candidate, content):
            # A slow reserve or a stalled downstream must not extend the
            # start window. An already-open stream keeps its own deadline.
            if bridge._clock() >= expiry:
                raise _deny()
            async with stream_transport(candidate, content) as bound:
                yield bound

        return await bridge.prepare_response(
            grant=grant,
            attempt=attempt,
            model_id=model_id,
            prompt=prompt,
            currently_authorized=checked,
            stream_transport=open_before_expiry,
            timeout_seconds=timeout_seconds,
        )
