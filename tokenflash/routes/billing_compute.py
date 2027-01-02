"""Read-only, tenant-aware unit prices for the instance type picker."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.tenant import cluster_visibility_conditions
from tokenflash.schemas.billing import BillingPlan, PricingRate, PricingScopeEnum
from tokenflash.schemas.billing_contracts import CARD, MACHINE
from tokenflash.schemas.clusters import Cluster
from tokenflash.schemas.common import DatabaseId
from tokenflash.schemas.gpu_instance_types import GPUInstanceType
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.schemas.tariff import Target
from tokenflash.server.billing_pricing import TariffBook, compute_quantities
from tokenflash.server.deps import SessionDep, TenantContextDep

router = APIRouter()


class ComputeTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Target
    clusters: list[DatabaseId] = Field(min_length=1, max_length=128)
    accelerated: bool


class ComputePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ComputeTarget] = Field(min_length=1, max_length=100)
    owner_principal_id: Optional[DatabaseId] = None


class ComputePrice(BaseModel):
    meter_type: str
    unit_scale: Decimal
    unit_price: Decimal
    currency: str
    time_band: str
    is_overage: bool


async def _snapshots(session, ctx, items):
    # Aggregated instance types are grouped by name. The billed SKU also
    # includes the cluster ID and the type's immutable definition.
    names = {item.name for item in items}
    clusters = {cid for item in items for cid in item.clusters}
    stmt = (
        select(
            GPUInstanceType.name, GPUInstanceType.cluster_id, GPUInstanceType.snapshot
        )
        .join(Cluster, Cluster.id == GPUInstanceType.cluster_id)
        .where(
            GPUInstanceType.deleted_at.is_(None),
            Cluster.deleted_at.is_(None),
            GPUInstanceType.name.in_(names),
            *cluster_visibility_conditions(ctx, Cluster),
        )
    )
    # Bound the number of parameters on SQLite and MySQL.
    result = {}
    ids = sorted(clusters)
    for offset in range(0, len(ids), 500):
        rows = await session.exec(
            stmt.where(Cluster.id.in_(ids[offset : offset + 500]))
        )
        for name, cid, snapshot in rows:
            result[name, cid] = snapshot
    return result


async def _book(session, owner, keys):
    rates = []
    stmt = select(PricingRate).where(
        PricingRate.deleted_at.is_(None),
        PricingRate.enabled.is_(True),
        PricingRate.meter_type.in_((MACHINE, CARD)),
        (PricingRate.scope_type == PricingScopeEnum.PLATFORM.value)
        | (
            (PricingRate.scope_type == PricingScopeEnum.ORGANIZATION.value)
            & (PricingRate.scope_id == owner)
        ),
    )
    targets = sorted(set(keys) | {"*"})
    for offset in range(0, len(targets), 500):
        rates.extend(
            (
                await session.exec(
                    stmt.where(
                        PricingRate.target_key.in_(targets[offset : offset + 500])
                    )
                )
            ).all()
        )
    plans = await session.exec(
        select(BillingPlan).where(
            BillingPlan.deleted_at.is_(None),
            BillingPlan.enabled.is_(True),
            BillingPlan.owner_principal_id == owner,
        )
    )
    return TariffBook(rates, plans.all())


def _quote(book, owner, now, item, snapshots, show_plan):
    # Never quote a single price for a placement with inconsistent rates.
    # A plan's overage is private and the remaining allowance is not a
    # guaranteed price. Do not fall through to a lower-priority rate.
    result = None
    quantities = compute_quantities(3600, int(item.accelerated))
    for cid in set(item.clusters):
        key = snapshots.get((item.name, cid))
        if not key:
            return None
        charges = book.price(owner, key, now, "compute", quantities)
        if len(charges) != 1:
            return None
        charge = charges[0]
        overage = charge.plan_id is not None
        if overage and not show_plan:
            return None
        current = ComputePrice(
            meter_type=charge.meter,
            unit_scale=charge.scale,
            unit_price=charge.unit_price,
            currency=charge.currency,
            time_band=charge.band,
            is_overage=overage,
        )
        if result is not None and current != result:
            return None
        result = current
    return result


@router.post("/rates/compute-preview")
async def compute_preview(
    payload: ComputePreview,
    session: SessionDep,
    ctx: TenantContextDep,
    response: Response,
) -> list[Optional[ComputePrice]]:
    """One unit price per input, in order, without creating usage or reserving quota."""
    response.headers["Cache-Control"] = "private, no-store"
    if ctx.user.kind != PrincipalType.USER:
        raise ForbiddenException(message="A user account is required to preview rates")
    owner = ctx.current_principal_id
    if payload.owner_principal_id is not None and payload.owner_principal_id != owner:
        if not ctx.is_platform_admin or owner is not None:
            raise ForbiddenException(message="Select the matching organization")
        owner = payload.owner_principal_id
    if owner is None:
        return [None] * len(payload.items)
    snapshots = await _snapshots(session, ctx, payload.items)
    book = await _book(session, owner, snapshots.values())
    now = datetime.now(timezone.utc)
    show_plan = ctx.is_platform_admin or ctx.org_role == OrgRole.OWNER
    return [
        _quote(book, owner, now, item, snapshots, show_plan) for item in payload.items
    ]
