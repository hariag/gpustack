"""Offline canonical target metadata for the single-local-target pilot."""

from dataclasses import dataclass
from typing import Optional

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.workspace_inference import WorkspaceInferenceDecision
from tokenflash.schemas.model_routes import (
    ModelRoute,
    ModelRouteTarget,
    TargetStateEnum,
)
from tokenflash.schemas.models import Model
from tokenflash.schemas.principals import Principal, PrincipalType


@dataclass(frozen=True)
class CanonicalLocalTarget:
    """An ACTIVE catalog link, not proof of a healthy or reachable worker."""

    decision: WorkspaceInferenceDecision
    route_target_id: int
    model_id: int


async def select_workspace_local_target(
    session: AsyncSession, decision: WorkspaceInferenceDecision
) -> Optional[CanonicalLocalTarget]:
    """Accept exactly one active link and require a same-owner local model.

    Unknown, stale or corrupt active links fail the pilot selection; never
    silently pick among multiple rows. Deleted/unavailable links aren't
    eligible. This intentionally excludes providers and LoRA overrides.
    """
    route = decision.route
    rows = (
        await session.exec(
            select(
                ModelRouteTarget.id,
                ModelRouteTarget.provider_id,
                ModelRouteTarget.overridden_model_name,
                Model.id,
                Model.owner_principal_id,
                Model.deleted_at,
            )
            .select_from(ModelRoute)
            .join(Principal, Principal.id == ModelRoute.owner_principal_id)
            .join(ModelRouteTarget, ModelRouteTarget.route_id == ModelRoute.id)
            # Keep invalid links in the bounded set so a healthy sibling
            # cannot hide an active link with missing or mismatched ownership.
            .outerjoin(Model, Model.id == ModelRouteTarget.model_id)
            .where(
                ModelRoute.id == route.id,
                ModelRoute.owner_principal_id == route.owner_principal_id,
                ModelRoute.deleted_at.is_(None),
                Principal.kind == PrincipalType.ORG,
                Principal.deleted_at.is_(None),
                ModelRouteTarget.state == TargetStateEnum.ACTIVE,
                ModelRouteTarget.deleted_at.is_(None),
            )
            .limit(2)
        )
    ).all()
    if len(rows) != 1:
        return None
    target_id, provider_id, override, model_id, model_owner, model_deleted = rows[0]
    if (
        provider_id is not None
        or override is not None
        or model_id is None
        or model_owner != route.owner_principal_id
        or model_deleted is not None
    ):
        return None
    return CanonicalLocalTarget(decision, target_id, model_id)
