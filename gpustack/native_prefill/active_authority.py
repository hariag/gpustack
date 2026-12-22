"""Use the existing server-side active assigned PD Worker authority."""

import asyncio


async def require_live_pd_role(client, row):
    """The public row is not proof of the private soft-delete state."""
    if row.pd_revision_id is None:
        raise ValueError("no assigned PD execution revision")
    config = await asyncio.to_thread(client.get_pd_execution_config, id=row.id)
    if config is None or row.role not in config.plan.roles:
        raise ValueError("the assigned PD role is no longer active")
