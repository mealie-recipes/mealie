"""add match_foods_with_ai to ai_provider_settings

Revision ID: 5b7e2c94d1af
Revises: a136609cde0f
Create Date: 2026-12-26 19:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "5b7e2c94d1af"
down_revision: str | None = "a136609cde0f"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade():
    with op.batch_alter_table("ai_provider_settings", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("match_foods_with_ai", sa.Boolean(), server_default=sa.sql.expression.false(), nullable=False)
        )


def downgrade():
    with op.batch_alter_table("ai_provider_settings", schema=None) as batch_op:
        batch_op.drop_column("match_foods_with_ai")
