"""White-label branding settings group, cache, and public projection builder."""

import hashlib
import json
import time
from typing import Dict, Optional

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.config.config import Config
from tokenflash.schemas.branding import (
    BRANDING_SLOTS,
    BrandingAsset,
    BrandingConfig,
    BrandingPublic,
)
from tokenflash.server.cache import (
    delete_cache_by_key,
    register_cache_clear_hook,
    register_key_invalidation_hook,
)
from tokenflash.server.settings import SettingSpec
from tokenflash.server.settings.reader import read_online_typed

BRANDING_SETTING_KEY = "branding"
BRANDING_CACHE_KEY = "branding"
_BRANDING_CACHE_TTL_SECONDS = 60.0

_branding_cache: Optional[tuple[float, BrandingPublic]] = None


def invalidate_branding_cache() -> None:
    """Clear the process-local branding snapshot cache."""
    global _branding_cache
    _branding_cache = None


register_cache_clear_hook(invalidate_branding_cache)
register_key_invalidation_hook(BRANDING_CACHE_KEY, invalidate_branding_cache)


async def broadcast_branding_invalidation() -> None:
    """Clear local branding cache and notify peer replicas via the coordinator."""
    invalidate_branding_cache()
    await delete_cache_by_key(_key=BRANDING_CACHE_KEY)


def get_cached_branding_sync() -> Optional[BrandingPublic]:
    """Return the warm branding snapshot without issuing database I/O."""
    if _branding_cache is None:
        return None
    expires_at, public = _branding_cache
    if time.monotonic() >= expires_at:
        return None
    return public


def build_asset_url(slot: str, sha256: str) -> str:
    return f"/v2/branding/assets/{slot}?v={sha256[:12]}"


def _compute_etag(config: BrandingConfig, assets: Dict[str, Optional[str]]) -> str:
    canonical = json.dumps(
        {"config": config.model_dump(), "assets": assets},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f'"{hashlib.sha256(canonical).hexdigest()[:24]}"'


async def get_public_branding(
    session: AsyncSession, cfg: Config, *, use_cache: bool = True
) -> BrandingPublic:
    """Load the active white-label branding configuration and asset URLs."""
    global _branding_cache
    if use_cache:
        cached = get_cached_branding_sync()
        if cached is not None:
            return cached

    online = await read_online_typed(session, cfg, BRANDING)
    config = online.value if online is not None else BrandingConfig()

    asset_rows = (
        await session.exec(select(BrandingAsset.slot, BrandingAsset.sha256))
    ).all()
    sha_by_slot = {slot: sha256 for slot, sha256 in asset_rows}
    assets: Dict[str, Optional[str]] = {
        slot: (
            build_asset_url(slot, sha_by_slot[slot]) if slot in sha_by_slot else None
        )
        for slot in BRANDING_SLOTS
    }
    etag = _compute_etag(config, assets)
    public = BrandingPublic(**config.model_dump(), assets=assets, etag=etag)
    _branding_cache = (time.monotonic() + _BRANDING_CACHE_TTL_SECONDS, public)
    return public


BRANDING = SettingSpec(
    key=BRANDING_SETTING_KEY,
    schema=BrandingConfig,
    deployment_fields=(),
    from_config=lambda _cfg: BrandingConfig().model_dump(),
    runtime_default=lambda _cfg: BrandingConfig().model_dump(),
)
