"""Tests for white-label branding validation, routes, HTML injection, and updates."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from tokenflash.api.auth import get_admin_user, get_current_user
from tokenflash.api.tenant import get_tenant_context
from tokenflash.routes import branding as branding_routes
from tokenflash.routes import ui as ui_routes
from tokenflash.routes import update as update_routes
from tokenflash.schemas.branding import (
    BrandingAsset,
    BrandingConfig,
    BrandingPublic,
    sanitize_svg,
    validate_and_normalize_asset,
)
from tokenflash.schemas.principals import PrincipalType
from tokenflash.server.deps import get_session
from tokenflash.server.settings import branding as branding_settings

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c\xc4\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_branding_config_validation():
    cfg = BrandingConfig(
        product_name="Acme AI",
        color_primary="#1a2b3c",
        docs_url="https://docs.acme.test",
    )
    assert cfg.product_name == "Acme AI"

    for bad_kwargs in (
        {"product_name": "   "},
        {"color_primary": "red"},
        {"docs_url": "javascript:alert(1)"},
        {"website_url": "ftp://example.com"},
        {"custom_css": "@import url('https://evil.test/x.css');"},
        {"custom_css": "</style><script>alert(1)</script>"},
        {"custom_css": "body { background: url(data:text/html,hi); }"},
    ):
        with pytest.raises(ValidationError):
            BrandingConfig(**bad_kwargs)


def test_svg_sanitizer_strips_active_content_and_rejects_doctype():
    dirty = (
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
        b"<script>alert(1)</script>"
        b'<a href="javascript:alert(2)"><rect width="10" height="10"/></a>'
        b"<foreignObject><body/></foreignObject>"
        b"</svg>"
    )
    cleaned = sanitize_svg(dirty)
    assert b"script" not in cleaned.lower()
    assert b"onload" not in cleaned.lower()
    assert b"javascript:" not in cleaned.lower()
    assert b"foreignobject" not in cleaned.lower()
    assert b"rect" in cleaned.lower()

    with pytest.raises(ValueError, match="DOCTYPE"):
        sanitize_svg(b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg/>')


def test_validate_asset_rejects_mismatched_and_oversized():
    ctype, data, digest = validate_and_normalize_asset("logo_light", TINY_PNG, None)
    assert ctype == "image/png"
    assert data == TINY_PNG
    assert len(digest) == 64

    with pytest.raises(ValueError, match="Unsupported image format"):
        validate_and_normalize_asset("logo_light", b"not-an-image", "image/png")

    with pytest.raises(ValueError, match="size limit"):
        validate_and_normalize_asset(
            "logo_light", TINY_PNG + b"0" * (2 * 1024 * 1024), "image/png"
        )


def _make_public_app() -> FastAPI:
    app = FastAPI()
    app.include_router(branding_routes.public_router, prefix="/v2")
    return app


def test_branding_public_endpoint_and_etag_304(monkeypatch):
    branding_settings.invalidate_branding_cache()
    public = BrandingPublic(
        product_name="AcmeCloud",
        assets={
            "logo_light": "/v2/branding/assets/logo_light?v=abc123def456",
            "logo_dark": None,
            "mini_logo_light": None,
            "mini_logo_dark": None,
            "favicon": None,
            "login_bg": None,
        },
        etag='"test-etag-1"',
    )
    monkeypatch.setattr(
        branding_routes, "get_public_branding", AsyncMock(return_value=public)
    )
    app = _make_public_app()
    app.dependency_overrides[get_session] = lambda: SimpleNamespace()
    with TestClient(app) as client:
        r1 = client.get("/v2/branding")
        assert r1.status_code == 200
        assert r1.json()["product_name"] == "AcmeCloud"
        assert r1.headers["etag"] == '"test-etag-1"'

        r2 = client.get("/v2/branding", headers={"If-None-Match": '"test-etag-1"'})
        assert r2.status_code == 304


def test_branding_asset_upload_and_serve(management_app, monkeypatch):
    store = {}

    class FakeExecResult:
        def __init__(self, row):
            self._row = row

        def first(self):
            return self._row

    class FakeSession:
        async def exec(self, stmt):
            return FakeExecResult(store.get("logo_light"))

        def add(self, obj):
            store[obj.slot] = obj

        async def delete(self, obj):
            store.pop(obj.slot, None)

        async def commit(self):
            return None

    admin = SimpleNamespace(id=1, is_admin=True, kind=PrincipalType.USER)
    ctx = SimpleNamespace(is_platform_admin=True, user=admin, current_principal_id=None)
    monkeypatch.setattr(management_app, "dependency_overrides", {})
    management_app.dependency_overrides[get_current_user] = lambda: admin
    management_app.dependency_overrides[get_admin_user] = lambda: admin
    management_app.dependency_overrides[get_tenant_context] = lambda: ctx
    management_app.dependency_overrides[get_session] = lambda: FakeSession()

    with TestClient(management_app) as client:
        upload = client.post(
            "/v2/system/settings/branding/assets/logo_light",
            files={"file": ("logo.png", TINY_PNG, "image/png")},
        )
        assert upload.status_code == 200
        payload = upload.json()
        assert payload["content_type"] == "image/png"
        assert payload["slot"] == "logo_light"

        deleted = client.delete("/v2/system/settings/branding/assets/logo_light")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True


def test_branding_svg_serve_sets_csp_sandbox():
    asset = BrandingAsset(
        id="asset-1",
        slot="logo_light",
        content_type="image/svg+xml",
        sha256="a" * 64,
        size_bytes=20,
        data=b"<svg></svg>",
        updated_by=1,
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    class FakeSession:
        async def exec(self, stmt):
            return SimpleNamespace(first=lambda: asset)

    app = _make_public_app()
    app.dependency_overrides[get_session] = lambda: FakeSession()
    with TestClient(app) as client:
        resp = client.get(f"/v2/branding/assets/logo_light?v={'a' * 12}")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in resp.headers["content-security-policy"]
    assert "immutable" in resp.headers["cache-control"]


def test_ui_html_injection_escapes_script_breakout():
    html_in = (
        '<html><head><title>TokenFlash</title>'
        '<link rel="icon" href="/old.png"></head><body></body></html>'
    )
    branding = BrandingPublic(
        product_name='</script><script>alert(1)</script>',
        assets={"favicon": "/v2/branding/assets/favicon?v=1234567890ab"},
        etag='"x"',
    )
    rendered = ui_routes._inject_branding_html(html_in, branding)
    assert "</script><script>alert(1)</script>" not in rendered
    assert "&lt;/script&gt;" in rendered
    assert "window.__TOKENFLASH_BRANDING__" in rendered
    assert "/v2/branding/assets/favicon?v=1234567890ab" in rendered


@pytest.mark.asyncio
async def test_update_route_respects_hide_update_check(monkeypatch):
    monkeypatch.setattr(
        update_routes,
        "get_global_config",
        lambda: SimpleNamespace(disable_update_check=False, update_check_url=""),
    )
    monkeypatch.setattr(
        branding_settings,
        "get_cached_branding_sync",
        lambda: BrandingPublic(hide_update_check=True),
    )
    res = await update_routes.update(refresh=True)
    assert res.status == "disabled"
