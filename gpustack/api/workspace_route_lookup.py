"""Offline lookup for exact published names. No router imports this module yet."""

from typing import Optional

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.workspace_inference import CanonicalRoute
from gpustack.schemas.model_routes import (
    ModelRoute,
    effective_route_name,
    validate_model_route_name,
)
from gpustack.schemas.principals import (
    Principal,
    PrincipalType,
    get_platform_principal_id,
)


async def resolve_published_workspace_route(
    session: AsyncSession, published_name: str
) -> Optional[CanonicalRoute]:
    """Return one exact non-deleted route, or None; not a visibility check.

    Only the built-in platform owner has an unprefixed name. Incomplete
    historical owner rows do not qualify. No model alias or runtime target
    lookup is supported. Two candidate rows are sufficient to reject
    duplicates or uncertain database collation matches without paging.
    """
    if not published_name or len(published_name) > 255:
        return None
    parts = published_name.split("/")
    if len(parts) > 2 or any(not part for part in parts):
        return None
    route_name = parts[-1]
    try:
        validate_model_route_name(route_name)
    except ValueError:
        return None
    platform_id = await get_platform_principal_id(session)
    statement = (
        select(
            ModelRoute.id,
            ModelRoute.owner_principal_id,
            ModelRoute.name,
            Principal.name,
        )
        .join(Principal, Principal.id == ModelRoute.owner_principal_id)
        .where(
            ModelRoute.name == route_name,
            ModelRoute.deleted_at.is_(None),
            Principal.deleted_at.is_(None),
            Principal.kind == PrincipalType.ORG,
        )
    )
    if len(parts) == 1:
        statement = statement.where(ModelRoute.owner_principal_id == platform_id)
    else:
        statement = statement.where(
            ModelRoute.owner_principal_id != platform_id, Principal.name == parts[0]
        )
    rows = (await session.exec(statement.limit(2))).all()
    if len(rows) != 1:
        return None
    route_id, owner_id, stored_name, owner_name = rows[0]
    if (
        effective_route_name(stored_name, owner_name, owner_id == platform_id)
        != published_name
    ):
        return None
    return CanonicalRoute(route_id, owner_id)
