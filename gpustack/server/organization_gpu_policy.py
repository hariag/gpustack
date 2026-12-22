"""Private PostgreSQL CAS for opted-in organization VRAM bytes.

No commit here: caller must first revalidate the actual actor and organization
scope using the standard identity locks. Scheduler callers use the same policy
row as the quota serialization point, after Worker/ModelInstance locks.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from gpustack.server.organization_gpu_footprint import MAX_BYTES


def _columns(table, *names):
    return sa.table(table, *(sa.column(name) for name in names))


policy = _columns(
    "org_gpu_quota_policy", "org_id", "revision", "limit_bytes", "updated_by", "updated_at"
)


@dataclass(frozen=True)
class GPUPolicy:
    org_id: int
    revision: int
    limit_bytes: int


async def write_gpu_policy(
    session, *, org_id: int, actor_id: int, expected_revision: int, limit_bytes: int
):
    """Return the new policy, or None when the expected revision did not win."""
    if session.get_bind().dialect.name != "postgresql":
        raise ValueError("Organization GPU limits require PostgreSQL")
    if not all(type(v) is int and 0 <= v <= MAX_BYTES for v in (
        org_id, actor_id, expected_revision, limit_bytes
    )) or not org_id or not actor_id or expected_revision == MAX_BYTES:
        raise ValueError("Invalid GPU quota policy update")
    values = dict(
        limit_bytes=limit_bytes,
        revision=expected_revision + 1,
        updated_by=actor_id,
        updated_at=datetime.now(timezone.utc),
    )
    if expected_revision == 0:
        stmt = insert(policy).values(org_id=org_id, **values).on_conflict_do_nothing()
    else:
        stmt = (
            sa.update(policy)
            .where(policy.c.org_id == org_id, policy.c.revision == expected_revision)
            .values(**values)
        )
    won = (
        await session.execute(
            stmt.returning(policy.c.org_id, policy.c.revision, policy.c.limit_bytes)
        )
    ).one_or_none()
    return GPUPolicy(*won) if won else None
