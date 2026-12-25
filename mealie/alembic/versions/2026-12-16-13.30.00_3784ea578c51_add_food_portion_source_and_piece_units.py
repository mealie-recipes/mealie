"""add food portion source, no-nutrition foods, and piece units

Revision ID: 3784ea578c51
Revises: 8af0ab6c0156
Create Date: 2026-12-16 13:30:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "3784ea578c51"
down_revision: str | None = "8af0ab6c0156"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade():
    # The portions that exist before this revision all come from FoodData Central
    with op.batch_alter_table("ingredient_food_portions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(), nullable=False, server_default="fdc"))

    with op.batch_alter_table("ingredient_foods", schema=None) as batch_op:
        batch_op.add_column(sa.Column("no_nutrition", sa.Boolean(), nullable=False, server_default=sa.false()))

    with op.batch_alter_table("ingredient_units", schema=None) as batch_op:
        batch_op.add_column(sa.Column("counts_pieces", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("ingredient_units", schema=None) as batch_op:
        batch_op.drop_column("counts_pieces")

    with op.batch_alter_table("ingredient_foods", schema=None) as batch_op:
        batch_op.drop_column("no_nutrition")

    with op.batch_alter_table("ingredient_food_portions", schema=None) as batch_op:
        batch_op.drop_column("source")
