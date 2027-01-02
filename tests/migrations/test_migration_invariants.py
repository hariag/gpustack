"""Repository-wide invariants for Alembic migration revisions."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from hack.check_migrations import check_downgrade_status


ROOT = Path(__file__).resolve().parents[2]
VERSIONS_DIR = ROOT / "tokenflash" / "migrations" / "versions"


def _load_scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))


def test_single_alembic_head():
    scripts = _load_scripts()
    heads = scripts.get_heads()
    assert len(heads) == 1, (
        f"Expected exactly 1 Alembic head, found {len(heads)}: {heads}. "
        "Rebase parallel migration branches onto the current head."
    )


def test_all_migration_files_are_reachable_in_revision_graph():
    scripts = _load_scripts()
    walked_paths = {
        Path(rev.path).resolve() for rev in scripts.walk_revisions("base", "heads")
    }
    disk_paths = {
        p.resolve() for p in VERSIONS_DIR.glob("*.py") if p.name != "__init__.py"
    }
    assert walked_paths == disk_paths


def test_every_migration_defines_downgrade_or_documents_irreversibility():
    noop_files = set()
    missing_downgrade = []

    for path in sorted(VERSIONS_DIR.glob("*.py")):
        if path.name == "__init__.py":
            continue
        source = path.read_text(encoding="utf-8")
        has_downgrade, undocumented_noop = check_downgrade_status(source)
        if not has_downgrade:
            missing_downgrade.append(path.name)
        elif undocumented_noop:
            noop_files.add(path.name)

    assert not missing_downgrade, f"Migrations missing downgrade(): {missing_downgrade}"
    assert not noop_files, (
        "Migrations with a no-op downgrade() must include a comment or "
        f"docstring describing why the reversal is unsafe: {sorted(noop_files)}"
    )
