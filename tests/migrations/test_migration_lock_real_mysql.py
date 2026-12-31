"""Opt-in real MySQL lock tests, restricted to the disposable local CI service."""

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from gpustack.utils.db import _mysql_migration_lock_name, migration_lock


@pytest.mark.parametrize("fail_migration", [False, True])
def test_mysql_lock_survives_commit_and_releases_after_migration(fail_migration):
    raw = os.environ.get("GPUSTACK_TEST_ATTRIBUTION_MYSQL")
    if not raw:
        pytest.skip("requires isolated local MySQL fixture")
    url = make_url(raw)
    assert url.drivername == "mysql+pymysql"
    assert url.host == "127.0.0.1" and url.database == "synthetic_attribution"
    assert url.username == "synthetic" and url.port is not None
    engine = create_engine(url, pool_pre_ping=True)
    name = "gpustack.db_migration"

    class SyntheticMigrationError(Exception):
        pass

    try:
        with engine.connect() as owner, engine.connect() as contender:
            scoped = _mysql_migration_lock_name(owner, name)
            assert owner.exec_driver_sql("SELECT CONNECTION_ID()").scalar_one() != (
                contender.exec_driver_sql("SELECT CONNECTION_ID()").scalar_one()
            )
            owner.commit()
            contender.commit()

            def probe():
                value = contender.execute(
                    text("SELECT GET_LOCK(:name, 0)"), {"name": scoped}
                ).scalar_one()
                contender.commit()
                return value

            def migrate():
                with migration_lock(owner, name, timeout_seconds=3):
                    assert probe() == 0
                    owner.execute(text("SELECT 1"))
                    owner.commit()
                    assert probe() == 0
                    owner.execute(text("SELECT 1"))
                    owner.rollback()
                    assert probe() == 0
                    if fail_migration:
                        raise SyntheticMigrationError()

            if fail_migration:
                with pytest.raises(SyntheticMigrationError):
                    migrate()
            else:
                migrate()
            assert probe() == 1
            contender.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": scoped})
            contender.commit()
    finally:
        engine.dispose()
