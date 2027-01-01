"""'hash long live tokens at rest'

Revision ID: 3f6b9c1d24a7
Revises: 1ec494ebe151
Create Date: 2027-01-01 08:10:00.000000

``long_live_tokens.token`` held the whole signed JWT, so a copy of the database, or of any
backup of it, was a list of working API tokens. From this revision the column holds the token's
SHA-256 hex digest, and authentication looks the row up by ``sha256(presented_token)``. The
existing rows are hashed in place, so tokens that were already issued keep working.
"""

import hashlib

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "3f6b9c1d24a7"
down_revision: str | None = "1ec494ebe151"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade():
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, token FROM long_live_tokens")).all()
    for row_id, token in rows:
        # A signed JWT always contains dots, and a hex digest never does, so a second pass is a no-op.
        if token and "." in token:
            conn.execute(
                sa.text("UPDATE long_live_tokens SET token = :token WHERE id = :id"),
                {"token": hashlib.sha256(token.encode()).hexdigest(), "id": row_id},
            )


def downgrade():
    # A hash cannot be reversed, so the hashed rows keep their value.
    pass
