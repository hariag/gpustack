"""Authenticated exchange-rate display. Publication is global and append-only."""

from datetime import datetime, timezone

from fastapi import APIRouter, Request, Response
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from tokenflash.api.exceptions import (
    ConflictException,
    ForbiddenException,
    InvalidException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.billing_fx import (
    BillingExchangeRate,
    ExchangeRateHistory,
    ExchangeRatesPublic,
    PublishExchangeRates,
)
from tokenflash.server.billing_fx import current_rate, initial_rate
from tokenflash.server.deps import PlatformAdminDep, SessionDep, TenantContextDep

router = APIRouter(prefix="/exchange-rates")
_STALE = "Exchange rates changed. Reload the current version before publishing."


def require_global_admin(ctx):
    if not ctx.is_platform_admin or ctx.current_principal_id is not None:
        raise ForbiddenException(
            message="Select all organizations as a platform administrator"
        )


@router.get("/current", response_model=ExchangeRatesPublic)
async def get_current(session: SessionDep, ctx: TenantContextDep, response: Response):
    # Public values only. Operator identity and internal reasons stay on the admin route.
    response.headers["Cache-Control"] = "no-store"
    return await current_rate(session)


@router.get("", response_model=list[ExchangeRateHistory])
async def get_history(
    session: SessionDep, ctx: TenantContextDep, admin: PlatformAdminDep
):
    require_global_admin(ctx)
    rows = list(
        (
            await session.exec(
                select(BillingExchangeRate).order_by(BillingExchangeRate.id.desc())
            )
        ).all()
    )
    if not rows or rows[-1].id != 1:
        rows.append(initial_rate())
    return rows


@router.post("", response_model=ExchangeRateHistory, status_code=201)
async def publish(
    payload: PublishExchangeRates,
    request: Request,
    session: SessionDep,
    ctx: TenantContextDep,
    admin: PlatformAdminDep,
):
    require_global_admin(ctx)
    with ManagementAudit(ctx, "billing_exchange_rate.publish", request) as audit:
        previous = await current_rate(session, publish=True)
        if payload.expected_version != previous.id:
            raise ConflictException(message=_STALE)
        rates = payload.rates.canonical()
        if rates == previous.rates:
            raise InvalidException(message="At least one exchange rate must change")
        record = BillingExchangeRate(
            id=previous.id + 1,
            effective_at=datetime.now(timezone.utc),
            rates=rates,
            published_by=ctx.user.id,
            note=payload.note,
        )
        session.add(record)
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictException(message=_STALE) from exc
        await session.refresh(record)
        audit.record("created", resource=record)
        return record
