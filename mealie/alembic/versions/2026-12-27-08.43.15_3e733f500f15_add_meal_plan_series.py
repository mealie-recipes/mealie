"""add meal plan series

Revision ID: 3e733f500f15
Revises: a136609cde0f
Create Date: 2026-12-27 08:43:15.706166

"""

import sqlalchemy as sa
from alembic import op

import mealie.db.migration_types

# revision identifiers, used by Alembic.
revision = "3e733f500f15"
down_revision: str | None = "a136609cde0f"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "group_meal_plan_series",
        sa.Column("id", mealie.db.migration_types.GUID(), nullable=False),
        sa.Column("group_id", mealie.db.migration_types.GUID(), nullable=False),
        sa.Column("household_id", mealie.db.migration_types.GUID(), nullable=False),
        sa.Column("user_id", mealie.db.migration_types.GUID(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("frequency", sa.String(), nullable=False),
        sa.Column("interval", sa.Integer(), nullable=False),
        sa.Column("until", sa.Date(), nullable=True),
        sa.Column("is_week_entry", sa.Boolean(), nullable=False),
        sa.Column("entry_type", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("recipe_id", mealie.db.migration_types.GUID(), nullable=True),
        sa.Column("recipe_scale", sa.Float(), nullable=False),
        sa.Column("generated_until", sa.Date(), nullable=False),
        sa.Column("created_at", mealie.db.migration_types.NaiveDateTime(), nullable=True),
        sa.Column("update_at", mealie.db.migration_types.NaiveDateTime(), nullable=True),
        sa.CheckConstraint("interval >= 1", name="ck_meal_plan_series_interval"),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["household_id"], ["households.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("group_meal_plan_series", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_group_meal_plan_series_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_group_meal_plan_series_group_id"), ["group_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_group_meal_plan_series_household_id"), ["household_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_group_meal_plan_series_recipe_id"), ["recipe_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_group_meal_plan_series_user_id"), ["user_id"], unique=False)

    with op.batch_alter_table("group_meal_plans", schema=None) as batch_op:
        batch_op.add_column(sa.Column("series_id", mealie.db.migration_types.GUID(), nullable=True))
        batch_op.add_column(sa.Column("series_date", sa.Date(), nullable=True))
        batch_op.create_index(batch_op.f("ix_group_meal_plans_series_id"), ["series_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_group_meal_plans_series_id", "group_meal_plan_series", ["series_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("group_meal_plans", schema=None) as batch_op:
        batch_op.drop_constraint("fk_group_meal_plans_series_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_group_meal_plans_series_id"))
        batch_op.drop_column("series_date")
        batch_op.drop_column("series_id")

    with op.batch_alter_table("group_meal_plan_series", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_group_meal_plan_series_user_id"))
        batch_op.drop_index(batch_op.f("ix_group_meal_plan_series_recipe_id"))
        batch_op.drop_index(batch_op.f("ix_group_meal_plan_series_household_id"))
        batch_op.drop_index(batch_op.f("ix_group_meal_plan_series_group_id"))
        batch_op.drop_index(batch_op.f("ix_group_meal_plan_series_created_at"))

    op.drop_table("group_meal_plan_series")
