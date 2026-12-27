import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests.utils.alembic_reader import ALEMBIC_MIGRATIONS, import_file


def test_meal_plan_series_migration_preserves_entries() -> None:
    path = next(ALEMBIC_MIGRATIONS.glob("*3e733f500f15*.py"))
    migration = import_file("add_meal_plan_series", path)
    engine = sa.create_engine("sqlite://")

    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        for table in ("groups", "households", "users", "recipes"):
            connection.exec_driver_sql(f"CREATE TABLE {table} (id CHAR(32) PRIMARY KEY)")
            connection.exec_driver_sql(f"INSERT INTO {table} VALUES ('owner')")
        connection.exec_driver_sql("CREATE TABLE group_meal_plans (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL)")
        connection.exec_driver_sql("INSERT INTO group_meal_plans VALUES (1, 'Pizza')")

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        assert connection.exec_driver_sql("SELECT series_id, series_date FROM group_meal_plans").one() == (None, None)
        connection.exec_driver_sql("""
            INSERT INTO group_meal_plan_series (id, group_id, household_id, user_id, recipe_id, start_date,
                frequency, interval, is_week_entry, entry_type, title, text, recipe_scale, generated_until)
            VALUES ('series', 'owner', 'owner', 'owner', 'owner', '2026-01-01', 'weekly', 1, FALSE,
                'dinner', 'Pizza', '', 1.0, '2026-01-01')
        """)
        connection.exec_driver_sql("UPDATE group_meal_plans SET series_id = 'series'")
        connection.exec_driver_sql("DELETE FROM recipes WHERE id = 'owner'")
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM group_meal_plan_series").scalar_one() == 0
        assert connection.exec_driver_sql("SELECT series_id FROM group_meal_plans").scalar_one() is None

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        assert not sa.inspect(connection).has_table("group_meal_plan_series")
        assert connection.exec_driver_sql("SELECT * FROM group_meal_plans").one() == (1, "Pizza")

    engine.dispose()
