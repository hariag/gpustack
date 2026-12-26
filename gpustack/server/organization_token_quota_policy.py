"""Revisioned daily token caps, independent of dispatch enrollment or billing."""

from datetime import datetime, timezone
from enum import Enum

import sqlalchemy as sa

from gpustack.server.organization_quota import (
    MAX_UNITS,
    QuotaKind,
    org_quota_counter,
    org_quota_reservation,
)

org_token_quota_policy = sa.Table(
    "org_token_quota_policy",
    sa.MetaData(),
    sa.Column("org_id", sa.BigInteger(), primary_key=True),
    sa.Column("revision", sa.BigInteger(), nullable=False),
    sa.Column("limit_units", sa.BigInteger(), nullable=False),
    sa.Column("updated_by", sa.BigInteger(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)


class PolicyConflict(str, Enum):
    STALE_REVISION = "stale_revision"
    ACTIVE_COUNTER_UNMANAGED = "active_counter_unmanaged"
    INCONSISTENT_POLICY = "inconsistent_policy"


def utc_period(now):
    return int(now.astimezone(timezone.utc).timestamp()) // 86400


async def write_token_limit(
    session, *, org_id, expected_revision, limit, actor_id, now
):
    """Caller holds the actual organization and topology locks until commit."""
    counter = org_quota_counter
    policy = org_token_quota_policy
    ck = (counter.c.org_id == org_id, counter.c.kind == QuotaKind.TOKEN.value)
    pk = policy.c.org_id == org_id

    current = (
        (await session.execute(sa.select(policy).where(pk))).mappings().one_or_none()
    )
    current_revision = current["revision"] if current else 0
    if current_revision != expected_revision or current_revision == MAX_UNITS:
        return PolicyConflict.STALE_REVISION

    # Serialize against real quota reservation and settlement, not just PUTs.
    previous = (
        (await session.execute(sa.select(counter).where(*ck).with_for_update()))
        .mappings()
        .one_or_none()
    )
    if current is None and previous is not None:
        return PolicyConflict.ACTIVE_COUNTER_UNMANAGED
    if current is not None and (
        previous is None or previous["limit_units"] != current["limit_units"]
    ):
        return PolicyConflict.INCONSISTENT_POLICY
    if previous is None:
        await session.execute(
            sa.insert(counter).values(
                org_id=org_id,
                kind=QuotaKind.TOKEN.value,
                period=utc_period(now),
                limit_units=limit,
                charged_units=0,
            )
        )
    else:
        # Deliberately do NOT touch period, charged_units or any proof/hold.
        await session.execute(sa.update(counter).where(*ck).values(limit_units=limit))
    values = dict(
        revision=current_revision + 1,
        limit_units=limit,
        updated_by=actor_id,
        updated_at=now,
    )
    if current is None:
        await session.execute(sa.insert(policy).values(org_id=org_id, **values))
    else:
        await session.execute(sa.update(policy).where(pk).values(**values))
    return None


async def get_token_policy_snapshot(session, *, org_id, now):
    """A statement-consistent snapshot, never calling reserved tokens billed."""
    policy = org_token_quota_policy
    counter = org_quota_counter
    reservation = org_quota_reservation
    period = utc_period(now)
    used = (
        sa.select(
            sa.func.coalesce(sa.func.sum(reservation.c.final_units), 0).label(
                "settled"
            ),
            sa.func.coalesce(
                sa.func.sum(
                    sa.case(
                        (
                            reservation.c.final_units.is_(None),
                            reservation.c.reserved_units,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("open_hold"),
        )
        .where(
            reservation.c.org_id == org_id,
            reservation.c.kind == QuotaKind.TOKEN.value,
            reservation.c.period == period,
        )
        .subquery()
    )
    stmt = (
        sa.select(
            policy.c.revision,
            policy.c.limit_units,
            counter.c.period,
            counter.c.charged_units,
            counter.c.limit_units.label("actual_limit"),
            used.c.settled,
            used.c.open_hold,
        )
        .select_from(
            policy.outerjoin(
                counter,
                sa.and_(
                    policy.c.org_id == counter.c.org_id,
                    counter.c.kind == QuotaKind.TOKEN.value,
                ),
            ).join(used, sa.true())
        )
        .where(policy.c.org_id == org_id)
    )
    row = (await session.execute(stmt)).mappings().one_or_none()
    at = datetime.fromtimestamp(period * 86400, timezone.utc).date()
    if row is None:
        return dict(
            organization_id=org_id,
            utc_date=at,
            revision=0,
            daily_limit=None,
            settled_tokens=None,
            open_hold_tokens=None,
            remaining_for_admission=None,
        )
    if row["actual_limit"] != row["limit_units"]:
        raise ValueError("Organization token quota policy and counter disagree")
    allocated = row["charged_units"] if row["period"] == period else 0
    return dict(
        organization_id=org_id,
        utc_date=at,
        revision=row["revision"],
        daily_limit=row["limit_units"],
        settled_tokens=int(row["settled"]),
        open_hold_tokens=int(row["open_hold"]),
        remaining_for_admission=max(0, row["limit_units"] - allocated),
    )
