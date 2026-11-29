from __future__ import annotations

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

INDEX_NAME = "idx_assets_owner"


def upgrade() -> None:
    op.create_index(INDEX_NAME, "assets", ["owner_id"], unique=False)


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="assets")
