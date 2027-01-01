"""The recipe repair must run on databases already beyond the v2.4 bundle."""

from pathlib import Path

from alembic import command
from alembic.config import Config
import sqlalchemy as sa


def test_recipe_repair_preserves_old_rows_and_is_repeatable(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'already_stamped.db'}")
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "tokenflash/migrations"),
    )
    config.set_main_option("sqlalchemy.url", str(engine.url))
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE principals (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE catalog_sources (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE catalog_model_entries (id INTEGER PRIMARY KEY)"
        )
        conn.exec_driver_sql("INSERT INTO catalog_sources (id) VALUES (71)")
        conn.exec_driver_sql("INSERT INTO catalog_model_entries (id) VALUES (72)")
    command.stamp(config, "d3a42ec7b6f1")
    # The intentionally minimal fixture models only this repair's schema.
    command.upgrade(config, "ea10c824d712")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO custom_recipes"
            " (id, scope_key, created_at, updated_at, name, revision, recipe)"
            " VALUES (1, 'owned-fixture', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'm', 1, '{}')"
        )
    command.downgrade(config, "d3a42ec7b6f1")
    command.upgrade(config, "ea10c824d712")
    with engine.begin() as conn:
        assert (
            conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            == "ea10c824d712"
        )
        inspector = sa.inspect(conn)
        assert inspector.has_table("custom_recipes")
        assert {
            column["name"] for column in inspector.get_columns("catalog_sources")
        } == {
            "id",
            "recipe_content",
            "recipe_content_hash",
            "recipe_remote_hash",
        }
        assert {
            column["name"] for column in inspector.get_columns("catalog_model_entries")
        } == {
            "id",
            "payload_hash",
        }
        assert conn.exec_driver_sql("SELECT id FROM catalog_sources").scalar_one() == 71
        assert (
            conn.exec_driver_sql("SELECT id FROM catalog_model_entries").scalar_one()
            == 72
        )
        assert (
            conn.exec_driver_sql("SELECT scope_key FROM custom_recipes").scalar_one()
            == "owned-fixture"
        )
        assert (
            inspector.get_foreign_keys("custom_recipes")[0]["referred_table"]
            == "principals"
        )
        assert inspector.get_unique_constraints("custom_recipes")[0][
            "column_names"
        ] == ["scope_key"]
