"""Compare user-facing MCP permissions and network annotations to the registry."""

import re
from pathlib import Path

import pytest

from tokenflash.server.assistant_tools import (
    ADMIN_ONLY_TOOLS,
    OPEN_WORLD_TOOLS,
    OWNER_ONLY_TOOLS,
    UI_ONLY_TOOLS,
    _TOOLS,
)

_ROOT = Path(__file__).resolve().parents[2]
_LANGUAGES = [
    (
        "docs",
        "Any authenticated",
        "Org Owner / Platform Admin",
        "Platform Admin",
        "External lookup",
    ),
    (
        "docs-i18n/zh",
        "任意已认证用户",
        "组织所有者 / 平台管理员",
        "平台管理员",
        "外部查询",
    ),
    (
        "docs-i18n/ja",
        "認証済みユーザー全般",
        "組織オーナー / プラットフォーム管理者",
        "プラットフォーム管理者",
        "外部参照",
    ),
    (
        "docs-i18n/ko",
        "인증된 모든 사용자",
        "조직 소유자 / 플랫폼 관리자",
        "플랫폼 관리자",
        "외부 조회",
    ),
]


@pytest.mark.parametrize("folder,member,owner,admin,external", _LANGUAGES)
def test_mcp_docs_match_visible_tools_and_annotations(
    folder, member, owner, admin, external
):
    page = (_ROOT / folder / "integrations" / "mcp-server.md").read_text(
        encoding="utf-8"
    )
    rows = re.findall(r"^\| `(\w+)` \| ([^|]+?) \| (.+) \|$", page, flags=re.MULTILINE)
    expected = set(_TOOLS) - UI_ONLY_TOOLS
    assert len(rows) == len(expected)
    assert {key for key, _, _ in rows} == expected
    assert "`openWorldHint: true`" in page
    assert "`openWorldHint: false`" in page
    for key, role, description in rows:
        required = member
        if key in OWNER_ONLY_TOOLS:
            required = owner
        if key in ADMIN_ONLY_TOOLS:
            required = admin
        assert role == required, key
        assert description.startswith(f"**{external}**") == (
            key in OPEN_WORLD_TOOLS
        ), key
