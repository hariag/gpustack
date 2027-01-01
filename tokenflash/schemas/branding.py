"""White-label branding schema, asset storage model, and payload validators."""

from datetime import datetime
import hashlib
import re
from typing import Dict, Literal, Optional
import xml.etree.ElementTree as ET

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Column, Integer, LargeBinary, String
from sqlalchemy.dialects import mysql
from sqlmodel import Field as SQLField, SQLModel

from tokenflash.schemas.common import UTCDateTime
from tokenflash.utils.url_security import URLSecurityError, validate_http_url

BRANDING_SLOTS = (
    "logo_light",
    "logo_dark",
    "mini_logo_light",
    "mini_logo_dark",
    "favicon",
    "login_bg",
)
BrandingSlot = Literal[
    "logo_light",
    "logo_dark",
    "mini_logo_light",
    "mini_logo_dark",
    "favicon",
    "login_bg",
]

MAX_BRANDING_ASSET_BYTES = 2 * 1024 * 1024
MAX_LOGIN_BG_ASSET_BYTES = 5 * 1024 * 1024
MAX_CUSTOM_CSS_CHARS = 16384

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_FORBIDDEN_CSS_RE = re.compile(
    r"(?:@import|</style|javascript\s*:|vbscript\s*:|expression\s*\(|"
    r"behavior\s*:|-moz-binding|url\s*\(\s*['\"]?\s*data\s*:\s*text/html)",
    re.IGNORECASE,
)
_FORBIDDEN_SVG_TAGS = frozenset(
    {
        "script",
        "foreignobject",
        "iframe",
        "object",
        "embed",
        "applet",
        "meta",
        "link",
        "base",
        "animate",
        "set",
        "animatetransform",
        "animatemotion",
        "handler",
    }
)
_DANGEROUS_URI_RE = re.compile(
    r"^\s*(?:(?:javascript|vbscript)\s*:|"
    r"data\s*:\s*(?:text/html|text/javascript|image/svg\+xml)\b)",
    re.IGNORECASE,
)
_SVG_URI_ATTRS = frozenset({"href", "xlink:href", "src", "action", "formaction"})


class BrandingAsset(SQLModel, table=True):
    """Binary image asset stored in the database for HA-safe white-label serving."""

    __tablename__ = "branding_assets"

    id: str = SQLField(sa_column=Column(String(36), primary_key=True))
    slot: str = SQLField(
        sa_column=Column(String(32), unique=True, index=True, nullable=False)
    )
    content_type: str = SQLField(sa_column=Column(String(64), nullable=False))
    sha256: str = SQLField(sa_column=Column(String(64), nullable=False))
    size_bytes: int = SQLField(sa_column=Column(Integer, nullable=False))
    data: bytes = SQLField(
        sa_column=Column(
            LargeBinary(length=16777215).with_variant(mysql.MEDIUMBLOB(), "mysql"),
            nullable=False,
        ),
        repr=False,
    )
    updated_by: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    updated_at: datetime = SQLField(sa_type=UTCDateTime)


def _validate_optional_url(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    try:
        validate_http_url(stripped, allowed_schemes=("http", "https"))
    except URLSecurityError as exc:
        raise ValueError(str(exc)) from None
    return stripped


def _validate_optional_hex(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if not _HEX_COLOR_RE.match(stripped):
        raise ValueError("Color must be a hex value like #RGB or #RRGGBB")
    return stripped


class BrandingConfig(BaseModel):
    """Runtime white-label settings persisted under system_settings.key='branding'."""

    model_config = ConfigDict(extra="forbid")

    product_name: str = Field(default="TokenFlash", min_length=1, max_length=80)
    product_tagline: str = Field(
        default="Fast Inference. Tokens at Scale.", max_length=200
    )
    company_name: str = Field(default="FANTTEC", max_length=120)
    copyright_text: Optional[str] = Field(default=None, max_length=240)
    login_layout: Literal["split", "centered"] = "split"
    login_title: Optional[str] = Field(default=None, max_length=120)
    login_subtitle: Optional[str] = Field(default=None, max_length=240)
    show_login_footer: bool = True
    color_primary: Optional[str] = None
    color_link: Optional[str] = None
    color_accent: Optional[str] = None
    custom_domain: Optional[str] = Field(default=None, max_length=253)
    default_theme_mode: Literal["light", "realDark", "auto"] = "auto"
    custom_css: Optional[str] = Field(default=None, max_length=MAX_CUSTOM_CSS_CHARS)
    docs_url: Optional[str] = None
    website_url: Optional[str] = None
    support_url: Optional[str] = None
    changelog_url: Optional[str] = None
    hide_community_links: bool = False
    hide_version_info: bool = False
    hide_update_check: bool = False

    @field_validator("product_name")
    @classmethod
    def check_product_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("product_name must not be blank")
        return stripped

    @field_validator("color_primary", "color_link", "color_accent")
    @classmethod
    def check_color(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_hex(value)

    @field_validator("custom_domain")
    @classmethod
    def check_custom_domain(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip().lower()
        if not stripped:
            return None
        if (
            "://" in stripped
            or "/" in stripped
            or any(ch.isspace() for ch in stripped)
            or not re.match(
                r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$",
                stripped,
            )
        ):
            raise ValueError("custom_domain must be a valid hostname without scheme")
        return stripped

    @field_validator("docs_url", "website_url", "support_url", "changelog_url")
    @classmethod
    def check_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_url(value)

    @field_validator("custom_css")
    @classmethod
    def check_custom_css(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if len(value) > MAX_CUSTOM_CSS_CHARS:
            raise ValueError(f"custom_css must be at most {MAX_CUSTOM_CSS_CHARS} chars")
        if _FORBIDDEN_CSS_RE.search(value):
            raise ValueError("custom_css contains disallowed directives or URLs")
        return value


class BrandingAssetRef(BaseModel):
    slot: str
    url: str
    sha256: str
    content_type: str
    size_bytes: int


class BrandingPublic(BrandingConfig):
    """Unauthenticated projection served to the browser prior to login."""

    assets: Dict[str, Optional[str]] = Field(default_factory=dict)
    etag: str = ""


def max_bytes_for_slot(slot: str) -> int:
    return MAX_LOGIN_BG_ASSET_BYTES if slot == "login_bg" else MAX_BRANDING_ASSET_BYTES


def detect_raster_content_type(raw: bytes) -> Optional[str]:
    """Identify supported raster image formats strictly from magic bytes."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith((b"\x00\x00\x01\x00", b"\x00\x00\x02\x00")):
        return "image/x-icon"
    return None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _clean_svg_element(element: ET.Element) -> None:
    for child in list(element):
        if _local_name(child.tag) in _FORBIDDEN_SVG_TAGS:
            element.remove(child)
        else:
            _clean_svg_element(child)

    for attr in list(element.attrib):
        name = _local_name(attr)
        val = element.attrib[attr]
        if name.startswith("on"):
            del element.attrib[attr]
        elif name in _SVG_URI_ATTRS and _DANGEROUS_URI_RE.match(val):
            del element.attrib[attr]
        elif name == "style" and _FORBIDDEN_CSS_RE.search(val):
            del element.attrib[attr]


def sanitize_svg(raw: bytes) -> bytes:
    """Validate and strip active content from an uploaded SVG document."""
    upper = raw.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError("SVG must not contain DOCTYPE or ENTITY declarations")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid SVG XML: {exc}") from None
    if _local_name(root.tag) != "svg":
        raise ValueError("SVG root element must be <svg>")
    _clean_svg_element(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


def validate_and_normalize_asset(
    slot: str, raw: bytes, declared_content_type: Optional[str]
) -> tuple[str, bytes, str]:
    """Validate size and content of a branding upload.

    Returns:
        Tuple of ``(content_type, normalized_bytes, sha256_hex)``.
    """
    if slot not in BRANDING_SLOTS:
        raise ValueError(f"Unsupported branding asset slot: {slot}")
    limit = max_bytes_for_slot(slot)
    if not raw:
        raise ValueError("Uploaded file is empty")
    if len(raw) > limit:
        raise ValueError(f"Asset exceeds the {limit // (1024 * 1024)} MiB size limit")

    raster_type = detect_raster_content_type(raw)
    if raster_type is not None:
        return raster_type, raw, hashlib.sha256(raw).hexdigest()

    declared = (declared_content_type or "").split(";", 1)[0].strip().lower()
    looks_like_svg = declared == "image/svg+xml" or b"<svg" in raw[:1024].lower()
    if looks_like_svg:
        cleaned = sanitize_svg(raw)
        return "image/svg+xml", cleaned, hashlib.sha256(cleaned).hexdigest()

    raise ValueError(
        "Unsupported image format; allowed formats are PNG, JPEG, WebP, ICO, and SVG"
    )
