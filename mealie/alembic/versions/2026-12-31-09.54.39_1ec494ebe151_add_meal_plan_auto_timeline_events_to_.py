"""add meal plan auto timeline events to household preferences

Revision ID: 1ec494ebe151
Revises: 6ae37584f7d4
Create Date: 2026-12-31 09:54:39.202714

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "1ec494ebe151"
down_revision: str | None = "6ae37584f7d4"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("household_preferences") as batch_op:
        batch_op.add_column(
            sa.Column("mealplan_auto_timeline_events", sa.Boolean(), server_default=sa.false(), nullable=False)
        )

    # Each meal plan entry belongs to its user's household.
    op.execute(
        sa.text("""
        UPDATE household_preferences
        SET mealplan_auto_timeline_events = TRUE
        WHERE household_id IN (
            SELECT users.household_id
            FROM group_meal_plans
            JOIN users ON users.id = group_meal_plans.user_id
        )
    """)
    )


def downgrade() -> None:
    with op.batch_alter_table("household_preferences") as batch_op:
        batch_op.drop_column("mealplan_auto_timeline_events")
