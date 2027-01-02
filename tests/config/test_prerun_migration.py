"""Choose the SQLite importer only for the first start of an empty target."""

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from tokenflash.cmd import prerun
from tokenflash.config.config import Config


@pytest.mark.parametrize(
    "state,expected",
    [
        ("sqlite-only", True),
        ("current-database", False),
        ("legacy-database", False),
        ("done", False),
        ("no-sqlite", False),
        ("not-requested", False),
        ("external-database", False),
    ],
)
def test_sqlite_import_guard_for_custom_data_dir(
    tmp_path, monkeypatch, state, expected
):
    base = tmp_path / "mounted-data"
    cfg = Config(
        data_dir=str(base),
        gateway_mode="disabled",
        database_url=(
            "postgresql://db.example.org/tokenflash"
            if state == "external-database"
            else None
        ),
    )
    monkeypatch.setattr(prerun, "DATA_MIGRATION", state != "not-requested")
    monkeypatch.setattr(prerun, "MIGRATION_DATA_DIR", None)
    env_file = tmp_path / "service.env"
    monkeypatch.setattr(prerun, "prepare_env", lambda *_: env_file)
    prerun.prepare_postgres_config(cfg)
    env = dict(line.split("=", 1) for line in env_file.read_text().splitlines())
    pgdata = Path(env["POSTGRES_DATA_DIR"])
    assert pgdata == base / "postgresql" / "data"
    assert not pgdata.exists()
    if state != "no-sqlite":
        (base / "database.db").write_bytes(b"stand-in")
    if state == "current-database":
        pgdata.mkdir()
        (pgdata / "PG_VERSION").write_text("17")
    if state == "legacy-database":
        (base / "postgres" / "data").mkdir(parents=True)
    if state == "done":
        marker = Path(env["STATE_MIGRATION_DONE_FILE"])
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()

    services = prerun.determine_dependency_services(cfg)
    assert ("tokenflash-migration" in services) is expected
    if state == "current-database":
        assert (pgdata / "PG_VERSION").read_text() == "17"


def test_postgres_paths_preserve_custom_mount_names(monkeypatch, tmp_path):
    path = tmp_path / "AI team's data"
    cfg = Config(data_dir=str(path), gateway_mode="disabled")
    env_file = tmp_path / "service.env"
    monkeypatch.setattr(prerun, "prepare_env", lambda *_: env_file)
    prerun.prepare_postgres_config(cfg)
    values = dict(line.split("=", 1) for line in shlex.split(env_file.read_text()))
    assert values["POSTGRES_DATA_DIR"] == str(path / "postgresql" / "data")
    assert values["DATA_DIR"] == str(path)
    assert values["LOG_DIR"] == str(path / "log")
    assert values["STATE_MIGRATION_DONE_FILE"] == str(
        path / "run" / "state_migration_done"
    )


@pytest.mark.parametrize("requested", [True, False])
def test_import_requires_file_and_server_role(monkeypatch, tmp_path, requested):
    monkeypatch.setattr(prerun, "DATA_MIGRATION", requested)
    monkeypatch.setattr(prerun, "MIGRATION_DATA_DIR", "")
    cfg = Config(data_dir=str(tmp_path), gateway_mode="disabled")
    (tmp_path / "database.db").mkdir()
    assert "tokenflash-migration" not in prerun.determine_dependency_services(cfg)
    worker = Config(
        data_dir=str(tmp_path / "worker"),
        server_url="https://tokenflash.example.org",
        token="registration-test",
    )
    (tmp_path / "worker" / "database.db").write_bytes(b"stand-in")
    assert "tokenflash-migration" not in prerun.determine_dependency_services(worker)


@pytest.mark.skipif(not shutil.which("bash"), reason="s6 uses Bash")
@pytest.mark.parametrize(
    "request_flag,legacy,expected",
    [
        ("true", "", True),
        ("True", "", True),
        ("false", "/old/flag", True),
        ("false", "", False),
    ],
)
def test_s6_embedded_import_and_completion_marker(
    tmp_path, monkeypatch, request_flag, legacy, expected
):
    """Run the real oneshot with a stand-in for the database importer."""
    mount = tmp_path / "AI team's dir"
    cfg = Config(data_dir=str(mount), gateway_mode="disabled")
    env_file = tmp_path / "db.env"
    monkeypatch.setattr(prerun, "prepare_env", lambda *_: env_file)
    monkeypatch.setattr(prerun, "DATA_MIGRATION", request_flag.lower() == "true")
    monkeypatch.setattr(prerun, "MIGRATION_DATA_DIR", legacy)
    prerun.prepare_postgres_config(cfg)
    (mount / "database.db").write_bytes(b"old SQLite snapshot")
    assert (
        "tokenflash-migration" in prerun.determine_dependency_services(cfg)
    ) is expected
    marker = prerun.get_migration_done_file(cfg)
    calls = tmp_path / "calls"
    scripts = Path(__file__).resolve().parents[2] / "pack/rootfs/etc/s6-overlay/scripts"
    (tmp_path / "base.sh").write_text(
        r"""
createDir() { mkdir -p "$1"; }
tokenflash() {
    printf '%s\n' "$@" >>"$CALLS"
    return "$IMPORT_RC"
}
"""
    )
    (tmp_path / "default-variables.sh").touch()
    script = (scripts / "tokenflash-migration.sh").read_text()
    assert "SCRIPT_ROOT=/etc/s6-overlay/scripts" in script
    script = script.replace(
        "SCRIPT_ROOT=/etc/s6-overlay/scripts", "SCRIPT_ROOT=$HELPERS"
    )

    def run(code):
        return subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            timeout=10,
            env={
                "PATH": "/usr/bin:/bin",
                "HELPERS": str(tmp_path),
                "CALLS": str(calls),
                "IMPORT_RC": str(code),
                "TOKENFLASH_POSTGRES_CONFIG": str(env_file),
                "TOKENFLASH_DATA_MIGRATION": request_flag,
                "TOKENFLASH_MIGRATION_DATA_DIR": legacy,
            },
        )

    if not expected:
        assert run(0).returncode == 0
        assert not calls.exists() and not marker.exists()
        return
    args = [
        "migrate",
        "--migration-data-dir",
        str(mount),
        "--database-url",
        f"postgresql://root@localhost:{cfg.database_port}/tokenflash",
    ]
    assert run(7).returncode != 0
    assert not marker.exists()
    assert calls.read_text().splitlines() == args
    assert run(0).returncode == 0
    assert marker.is_file()
    assert "tokenflash-migration" not in prerun.determine_dependency_services(cfg)
    assert run(9).returncode == 0
    assert calls.read_text().splitlines() == args * 2


@pytest.mark.skipif(not shutil.which("bash"), reason="s6 uses Bash")
def test_entrypoint_keeps_one_argument_per_path(tmp_path):
    root = Path(__file__).resolve().parents[2]
    entry = (root / "pack/entrypoint.sh").read_text()
    # Substitute only the container paths, including the init executable.
    entry = entry.replace(
        "source /etc/s6-overlay/scripts/base.sh",
        "TOKENFLASH_GATEWAY_CONFIG=$PWD/fake.env",
    )
    entry = entry.replace("/run/tokenflash/args", "$PWD/args")
    entry = entry.replace("exec /init ", "printf '%s\\n' ")
    assert "/run/tokenflash/args" not in entry
    assert (
        "exec /init" not in entry and "TOKENFLASH_GATEWAY_CONFIG=$PWD/fake.env" in entry
    )
    values = ["--data-dir", str(tmp_path / "Team's data"), "--log-dir", "custom * logs"]
    result = subprocess.run(
        ["bash", "-c", entry, "entry", *values],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert (tmp_path / "args").read_text().splitlines() == values
    assert result.stdout.splitlines()[-6:] == ["tokenflash", "start", *values]
