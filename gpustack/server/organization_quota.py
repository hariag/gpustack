"""Default-off quota reservation primitive for isolated organization review.

No router, scheduler, gateway, database initializer, or feature flag imports
this module. An integrator must provision these tables by reviewed migration
and call admission before dispatch, using the *authorized consumer* org for
tokens and the owning org's placement for GPU units, including on a shared
cluster. The caller owns each transaction and must commit before dispatch.

One row per organization and kind is the serialization point. Token UTC-day
windows may only advance; an old request cannot reopen an old counter. An
uncertain attempt stays charged. A verified terminal receipt can reconcile
once, using a new transaction after dispatch. This is not billing.
"""

from dataclasses import dataclass
from enum import Enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    insert,
    select,
    false,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

# Use a separate metadata until deliberately wired into a reviewed migration.
quota_metadata = MetaData()
org_quota_counter = Table(
    "org_quota_counter",
    quota_metadata,
    Column("org_id", BigInteger, primary_key=True),
    Column("kind", String(16), primary_key=True),
    Column("period", BigInteger, nullable=False),
    Column("limit_units", BigInteger, nullable=False),
    Column("charged_units", BigInteger, nullable=False),
    CheckConstraint("period >= 0 AND limit_units >= 0 AND charged_units >= 0"),
)
org_quota_reservation = Table(
    "org_quota_reservation",
    quota_metadata,
    Column("org_id", BigInteger, primary_key=True),
    Column("kind", String(16), primary_key=True),
    Column("attempt_id", String(64), primary_key=True),
    Column("period", BigInteger, nullable=False),
    Column("reserved_units", BigInteger, nullable=False),
    Column("final_units", BigInteger),
    CheckConstraint("reserved_units > 0 AND period >= 0"),
    CheckConstraint("final_units >= 0 AND final_units <= reserved_units"),
)

# A separate, default-off table. Stable operation and physical attempt differ.
org_quota_dispatch_binding = Table(
    "org_quota_dispatch_binding",
    quota_metadata,
    Column("org_id", BigInteger, primary_key=True),
    Column("kind", String(16), primary_key=True),
    Column("operation_id", String(64), primary_key=True),
    Column("dispatch_attempt_id", String(32), nullable=False),
    Column("binding_digest", String(64), nullable=False),
    Column("opened", Boolean, nullable=False),
    Column("cancelled_before_open", Boolean, nullable=False, server_default=false()),
    CheckConstraint(
        "NOT (opened AND cancelled_before_open)", name="ck_workspace_open_or_cancelled"
    ),
    Column("terminal_digest", String(64)),
    Column("terminal_input_units", BigInteger),
    Column("terminal_output_units", BigInteger),
    Column("terminal_cached_input_units", BigInteger),
    Column("terminal_upstream_id", String(255)),
    Column("terminal_recorded_at", DateTime(timezone=True)),
    CheckConstraint(
        "(terminal_digest IS NULL AND terminal_input_units IS NULL "
        "AND terminal_output_units IS NULL) OR "
        "(opened AND terminal_digest IS NOT NULL "
        "AND terminal_input_units IS NOT NULL AND terminal_input_units > 0 "
        "AND terminal_output_units IS NOT NULL AND terminal_output_units > 0)",
        name="ck_org_quota_full_terminal",
    ),
)

# This marker is private and intentionally outlives a moved/archived detail
# row; normal request-id semantics on the usage table are not changed.
org_quota_native_detail = Table(
    "org_quota_native_detail",
    quota_metadata,
    Column("operation_id", String(64), primary_key=True),
    Column("org_id", BigInteger, nullable=False),
    Column("dispatch_attempt_id", String(32), nullable=False),
    Column("terminal_digest", String(64), nullable=False),
    Column("detail_id", BigInteger, nullable=False, unique=True),
)


MAX_UNITS = (1 << 63) - 1


class QuotaKind(str, Enum):
    GPU = "gpu"
    TOKEN = "token"


class QuotaOutcome(str, Enum):
    RESERVED = "reserved"
    # Retry callers must not dispatch again. In doubt, leave the charge held.
    REPLAY = "replay"
    EXHAUSTED = "exhausted"
    NOT_CONFIGURED = "not_configured"
    STALE_PERIOD = "stale_period"
    CONFLICT = "conflict"
    NOT_RESERVED = "not_reserved"
    RECONCILED = "reconciled"


@dataclass(frozen=True)
class QuotaRequest:
    org_id: int
    kind: QuotaKind
    # GPUs use period 0; tokens use a UTC Unix day number from a trusted clock.
    period: int
    attempt_id: str
    units: int

    def __post_init__(self) -> None:
        if (
            type(self.org_id) is not int
            or not 0 < self.org_id <= MAX_UNITS
            or not isinstance(self.kind, QuotaKind)
            or type(self.period) is not int
            or not 0 <= self.period <= MAX_UNITS
            or (self.kind is QuotaKind.GPU and self.period != 0)
            or (self.kind is QuotaKind.TOKEN and self.period == 0)
            or not isinstance(self.attempt_id, str)
            or not 1 <= len(self.attempt_id) <= 64
            or not self.attempt_id.isascii()
            or any(not (ch.isalnum() or ch in "-_") for ch in self.attempt_id)
            or type(self.units) is not int
            or not 0 < self.units <= MAX_UNITS
        ):
            raise ValueError("Invalid organization quota request")


def _counter_key(request: QuotaRequest):
    c = org_quota_counter.c
    return c.org_id == request.org_id, c.kind == request.kind.value


def _reservation_key(request: QuotaRequest):
    c = org_quota_reservation.c
    return (
        c.org_id == request.org_id,
        c.kind == request.kind.value,
        c.attempt_id == request.attempt_id,
    )


async def _lock_counter(session: AsyncSession, request: QuotaRequest):
    # UPDATE is the first statement so SQLite takes its write lock before
    # reads; on PostgreSQL only the targeted org/kind row is locked. No
    # application-level lock or check-then-write across different sessions.
    counter = org_quota_counter.c
    state = await session.execute(
        update(org_quota_counter)
        .where(*_counter_key(request))
        .values(charged_units=counter.charged_units)
        .returning(counter.period, counter.limit_units, counter.charged_units)
    )
    return state.one_or_none()


async def reserve_organization_quota(
    session: AsyncSession, request: QuotaRequest
) -> QuotaOutcome:
    """Reserve before dispatch; only RESERVED followed by commit permits use."""
    counter = await _lock_counter(session, request)
    if counter is None:
        return QuotaOutcome.NOT_CONFIGURED
    existing = (
        await session.execute(
            select(org_quota_reservation).where(*_reservation_key(request))
        )
    ).one_or_none()
    if existing is not None:
        if (
            existing.period != request.period
            or existing.reserved_units != request.units
        ):
            return QuotaOutcome.CONFLICT
        return QuotaOutcome.REPLAY

    if request.period < counter.period:
        return QuotaOutcome.STALE_PERIOD
    charged = counter.charged_units if request.period == counter.period else 0
    # Compare before adding to avoid overflowing BIGINT even on malformed
    # legacy states or a limit lowered below existing allocations.
    if request.units > counter.limit_units - charged:
        return QuotaOutcome.EXHAUSTED

    await session.execute(
        update(org_quota_counter)
        .where(*_counter_key(request))
        .values(period=request.period, charged_units=charged + request.units)
    )
    await session.execute(
        insert(org_quota_reservation).values(
            org_id=request.org_id,
            kind=request.kind.value,
            attempt_id=request.attempt_id,
            period=request.period,
            reserved_units=request.units,
        )
    )
    return QuotaOutcome.RESERVED


async def reconcile_organization_quota(
    session: AsyncSession, request: QuotaRequest, *, verified_units: int
) -> QuotaOutcome:
    """Apply verified usage or release proven-finished GPUs, once.

    A caller with missing/uncertain evidence must not invoke this operation.
    For GPU reservations use zero only when the placement no longer consumes
    resources; for Token reservations report actual input + output tokens.
    A receipt above the upper bound preserves the charge and reports CONFLICT;
    such a receipt invalidates the integrator's enforcement assumptions.
    """
    if (
        type(verified_units) is not int
        or not 0 <= verified_units <= request.units
        or (request.kind is QuotaKind.GPU and verified_units != 0)
    ):
        return QuotaOutcome.CONFLICT
    counter = await _lock_counter(session, request)
    if counter is None:
        return QuotaOutcome.NOT_CONFIGURED
    existing = (
        await session.execute(
            select(org_quota_reservation).where(*_reservation_key(request))
        )
    ).one_or_none()
    if existing is None:
        return QuotaOutcome.NOT_RESERVED
    if existing.period != request.period or existing.reserved_units != request.units:
        return QuotaOutcome.CONFLICT
    if existing.final_units is not None:
        return (
            QuotaOutcome.REPLAY
            if existing.final_units == verified_units
            else QuotaOutcome.CONFLICT
        )

    if request.period > counter.period:
        return QuotaOutcome.CONFLICT
    if request.period == counter.period:
        released = request.units - verified_units
        if released > counter.charged_units:
            return QuotaOutcome.CONFLICT
        await session.execute(
            update(org_quota_counter)
            .where(*_counter_key(request))
            .values(charged_units=counter.charged_units - released)
        )
    await session.execute(
        update(org_quota_reservation)
        .where(*_reservation_key(request))
        .values(final_units=verified_units)
    )
    return QuotaOutcome.RECONCILED
