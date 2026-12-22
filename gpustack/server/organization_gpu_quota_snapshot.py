"""Read organization GPU review totals without inferring device occupancy."""

import sqlalchemy as sa

from gpustack.server.organization_gpu_footprint import MAX_BYTES
from gpustack.server.organization_gpu_policy import policy


cluster = sa.table("clusters", sa.column("id"), sa.column("owner_principal_id"))
lease = sa.table(
    "org_gpu_quota_lease",
    sa.column("org_id"),
    sa.column("lease_id"),
    sa.column("cluster_id"),
    sa.column("reserved_bytes"),
    sa.column("released_at"),
)
member = sa.table(
    "org_gpu_quota_member",
    sa.column("org_id"),
    sa.column("lease_id"),
    sa.column("stop_confirmed_at"),
)


async def read_gpu_policy_snapshot(session, *, org_id: int) -> dict:
    """Read the policy and all still held bytes in one PostgreSQL statement."""
    known_cluster = sa.exists(
        sa.select(cluster.c.id).where(
            cluster.c.id == lease.c.cluster_id,
            cluster.c.owner_principal_id == org_id,
        )
    )
    stop_observed = sa.exists(
        sa.select(1)
        .select_from(member)
        .where(
            member.c.org_id == lease.c.org_id,
            member.c.lease_id == lease.c.lease_id,
            member.c.stop_confirmed_at.is_not(None),
        )
    )
    totals = (
        sa.select(
            sa.func.coalesce(sa.func.sum(lease.c.reserved_bytes), 0).label("held"),
            sa.func.coalesce(
                sa.func.sum(sa.case((stop_observed, lease.c.reserved_bytes), else_=0)),
                0,
            ).label("stop_observed"),
            sa.func.count().filter(~known_cluster).label("unproven_cluster"),
        )
        .select_from(lease)
        .where(lease.c.org_id == org_id, lease.c.released_at.is_(None))
        .subquery()
    )
    cap, revision, held, observed, unproven = (
        await session.execute(
            sa.select(
                policy.c.limit_bytes,
                policy.c.revision,
                totals.c.held,
                totals.c.stop_observed,
                totals.c.unproven_cluster,
            ).select_from(totals.outerjoin(policy, policy.c.org_id == org_id))
        )
    ).one()
    if unproven or not 0 <= observed <= held <= MAX_BYTES:
        raise ValueError("Unreconciled ownership or byte count")
    if revision is None:
        if cap is not None or held:
            raise ValueError("Unmanaged GPU claims cannot be adopted")
        return {
            "organization_id": org_id,
            "revision": "0",
            "limit_bytes": None,
            "unreleased_reserved_bytes": None,
            "stop_observed_unreleased_bytes": None,
            "policy_headroom_bytes": None,
        }
    if cap is None or not 0 < revision <= MAX_BYTES or not 0 <= cap <= MAX_BYTES:
        raise ValueError("Invalid persisted GPU policy")
    return {
        "organization_id": org_id,
        "revision": str(revision),
        "limit_bytes": str(cap),
        "unreleased_reserved_bytes": str(int(held)),
        "stop_observed_unreleased_bytes": str(int(observed)),
        "policy_headroom_bytes": str(int(max(cap - held, 0))),
    }
