"""Public branding bootstrap endpoints and admin asset upload/delete routes."""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, File, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlmodel import select

from tokenflash.api.exceptions import InvalidException, NotFoundException
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.branding import (
    BRANDING_SLOTS,
    BrandingAsset,
    BrandingAssetRef,
    BrandingPublic,
    max_bytes_for_slot,
    validate_and_normalize_asset,
)
from tokenflash.server.deps import PlatformAdminDep, SessionDep
from tokenflash.server.settings.branding import (
    broadcast_branding_invalidation,
    build_asset_url,
    get_public_branding,
)

public_router = APIRouter()
admin_router = APIRouter()

_CACHE_REVALIDATE = "no-cache"
_CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
_SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def _resolve_config(request: Request):
    app_state = request.app.state
    return getattr(app_state, "server_config", None) or getattr(
        app_state, "config", None
    )


@public_router.get("/branding", response_model=BrandingPublic)
async def read_branding(request: Request, response: Response, session: SessionDep):
    """Return unauthenticated white-label configuration and asset URLs."""
    cfg = _resolve_config(request)
    public = await get_public_branding(session, cfg)
    if_none_match = request.headers.get("if-none-match")
    if if_none_match and public.etag in (
        tag.strip() for tag in if_none_match.split(",")
    ):
        return Response(
            status_code=304,
            headers={"ETag": public.etag, "Cache-Control": _CACHE_REVALIDATE},
        )
    response.headers["ETag"] = public.etag
    response.headers["Cache-Control"] = _CACHE_REVALIDATE
    return public


@public_router.get("/branding/assets/{slot}")
async def read_branding_asset(
    slot: str,
    session: SessionDep,
    v: Optional[str] = None,
):
    """Serve a database-backed branding image asset with safe headers."""
    if slot not in BRANDING_SLOTS:
        raise NotFoundException(message="Branding asset not found")
    asset = (
        await session.exec(select(BrandingAsset).where(BrandingAsset.slot == slot))
    ).first()
    if asset is None:
        raise NotFoundException(message="Branding asset not found")
    headers = {
        "X-Content-Type-Options": "nosniff",
        "ETag": f'"{asset.sha256[:24]}"',
        "Cache-Control": (
            _CACHE_IMMUTABLE if v and v == asset.sha256[:12] else _CACHE_REVALIDATE
        ),
    }
    if asset.content_type == "image/svg+xml":
        headers["Content-Security-Policy"] = _SVG_CSP
    return Response(content=asset.data, media_type=asset.content_type, headers=headers)


_UPLOAD_FILE = File(...)


@admin_router.post("/branding/assets/{slot}", response_model=BrandingAssetRef)
async def upload_branding_asset(
    slot: str,
    request: Request,
    session: SessionDep,
    ctx: PlatformAdminDep,
    file: UploadFile = _UPLOAD_FILE,
):
    """Validate and store a white-label image asset for the given slot."""
    with ManagementAudit(ctx, "branding.asset.upload", request) as audit:
        if slot not in BRANDING_SLOTS:
            raise InvalidException(message=f"Unsupported branding asset slot: {slot}")
        limit = max_bytes_for_slot(slot)
        raw = await file.read(limit + 1)
        if len(raw) > limit:
            raise InvalidException(
                message=f"Asset exceeds the {limit // (1024 * 1024)} MiB size limit"
            )
        try:
            content_type, normalized, sha256 = validate_and_normalize_asset(
                slot, raw, file.content_type
            )
        except ValueError as exc:
            raise InvalidException(message=str(exc)) from None

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        existing = (
            await session.exec(select(BrandingAsset).where(BrandingAsset.slot == slot))
        ).first()
        if existing is not None:
            existing.content_type = content_type
            existing.sha256 = sha256
            existing.size_bytes = len(normalized)
            existing.data = normalized
            existing.updated_by = ctx.user.id
            existing.updated_at = now
            session.add(existing)
            target = existing
        else:
            target = BrandingAsset(
                id=str(uuid4()),
                slot=slot,
                content_type=content_type,
                sha256=sha256,
                size_bytes=len(normalized),
                data=normalized,
                updated_by=ctx.user.id,
                updated_at=now,
            )
            session.add(target)
        await session.commit()
        await broadcast_branding_invalidation()
        audit.record("uploaded", resource=target)
        return BrandingAssetRef(
            slot=slot,
            url=build_asset_url(slot, sha256),
            sha256=sha256,
            content_type=content_type,
            size_bytes=len(normalized),
        )


@admin_router.delete("/branding/assets/{slot}")
async def delete_branding_asset(
    slot: str,
    request: Request,
    session: SessionDep,
    ctx: PlatformAdminDep,
):
    """Remove a custom branding image asset so the console reverts to its default."""
    with ManagementAudit(ctx, "branding.asset.delete", request) as audit:
        if slot not in BRANDING_SLOTS:
            raise InvalidException(message=f"Unsupported branding asset slot: {slot}")
        existing = (
            await session.exec(select(BrandingAsset).where(BrandingAsset.slot == slot))
        ).first()
        deleted = False
        if existing is not None:
            await session.delete(existing)
            await session.commit()
            deleted = True
        await broadcast_branding_invalidation()
        audit.record("deleted", resource=existing)
        return JSONResponse({"slot": slot, "deleted": deleted})
