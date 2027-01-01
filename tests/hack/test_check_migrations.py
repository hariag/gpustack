"""Migration diff guardrails catch released edits and undocumented no-op downgrades."""

from pathlib import Path
import subprocess

import pytest

from hack.check_migrations import (
    MIGRATIONS_REL_DIR,
    check_released_immutability,
    collect_released_files_by_tag,
    list_stable_tags,
    validate_migration_source,
)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def test_collect_released_files_covers_diverged_maintenance_tags(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    mig_dir = tmp_path / MIGRATIONS_REL_DIR
    mig_dir.mkdir(parents=True)

    (mig_dir / "2026_01_01_0000-base_init.py").write_text("revision = 'base'\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "tag", "v2.3.0")

    _git(tmp_path, "checkout", "-b", "v2.3-dev")
    (mig_dir / "2026_02_01_0000-patch_only.py").write_text("revision = 'patch'\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "patch")
    _git(tmp_path, "tag", "v2.3.1")

    _git(tmp_path, "checkout", "main")
    (mig_dir / "2026_03_01_0000-minor_next.py").write_text("revision = 'minor'\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "minor")
    _git(tmp_path, "tag", "v2.4.0")

    tags = list_stable_tags(tmp_path)
    assert tags == ["v2.3.0", "v2.3.1", "v2.4.0"]
    released = collect_released_files_by_tag(tmp_path, tags, MIGRATIONS_REL_DIR)
    patch_rel = f"{MIGRATIONS_REL_DIR}/2026_02_01_0000-patch_only.py"
    assert released[patch_rel] == "v2.3.1"
    errors = check_released_immutability([("M", patch_rel)], released)
    assert len(errors) == 1
    assert "v2.3.1" in errors[0]


def test_released_immutability_blocks_modified_and_deleted_released_files():
    released = {
        "tokenflash/migrations/versions/2026_10_30_1600-c8d3e6f1a902_v2_3_1_database_changes.py"
    }
    errors = check_released_immutability(
        [
            (
                "M",
                "tokenflash/migrations/versions/2026_10_30_1600-c8d3e6f1a902_v2_3_1_database_changes.py",
            ),
            (
                "A",
                "tokenflash/migrations/versions/2026_12_15_0100-111111111111_new_change.py",
            ),
        ],
        released,
        "v2.3.1",
    )
    assert len(errors) == 1
    assert "v2.3.1" in errors[0]


@pytest.mark.parametrize("body", ["pass", "return", "return None", "..."])
def test_validate_migration_source_flags_undocumented_noop_downgrades(body):
    source = f"""
def upgrade() -> None:
    pass

def downgrade() -> None:
    {body}
"""
    errors = validate_migration_source("rev.py", source)
    assert any("no-op" in err for err in errors)


def test_validate_migration_source_flags_missing_downgrade():
    source = """
def upgrade() -> None:
    pass
"""
    errors = validate_migration_source("rev.py", source)
    assert any("missing downgrade()" in err for err in errors)


@pytest.mark.parametrize(
    "downgrade_body",
    [
        "# Irreversible data backfill.\n    pass",
        '"""Irreversible data backfill."""\n    pass',
        'op.drop_column("models", "foo")',
    ],
)
def test_validate_migration_source_accepts_real_or_documented_downgrades(
    downgrade_body,
):
    source = f"""
from alembic import op

def upgrade() -> None:
    pass

def downgrade() -> None:
    {downgrade_body}
"""
    assert validate_migration_source("rev.py", source) == []


def test_released_import_requires_exact_tagged_tree_entry(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "commit", "--allow-empty", "-m", "fork base")
    _git(tmp_path, "checkout", "-b", "release")
    rel_path = f"{MIGRATIONS_REL_DIR}/patch.py"
    migration = tmp_path / rel_path
    migration.parent.mkdir(parents=True)
    migration.write_text("revision = 'patch'\n")
    _git(tmp_path, "add", rel_path)
    _git(tmp_path, "commit", "-m", "released patch")
    _git(tmp_path, "tag", "v2.3.2")
    _git(tmp_path, "checkout", "main")
    released = {rel_path: "v2.3.2"}

    # Absent or modified additions must fail. Only the exact tagged Git tree
    # entry introduced to a fork that did not carry it is an allowed import.
    assert check_released_immutability([("A", rel_path)], released, repo_root=tmp_path)
    _git(tmp_path, "checkout", "v2.3.2", "--", rel_path)
    _git(tmp_path, "commit", "-m", "import exact release")
    assert (
        check_released_immutability([("A", rel_path)], released, repo_root=tmp_path)
        == []
    )
    assert check_released_immutability([("M", rel_path)], released, repo_root=tmp_path)
    assert check_released_immutability([("D", rel_path)], released, repo_root=tmp_path)

    migration.write_text("revision = 'changed'\n")
    _git(tmp_path, "add", rel_path)
    _git(tmp_path, "commit", "-m", "different bytes")
    assert check_released_immutability([("A", rel_path)], released, repo_root=tmp_path)

    _git(tmp_path, "checkout", "v2.3.2", "--", rel_path)
    _git(tmp_path, "update-index", "--chmod=+x", rel_path)
    _git(tmp_path, "commit", "-m", "different mode")
    assert check_released_immutability([("A", rel_path)], released, repo_root=tmp_path)
