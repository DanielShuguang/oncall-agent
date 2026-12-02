from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

INDEX_NAME = "idx_tickets_requester_asset_created"


def upgrade() -> None:
    op.create_index(
        INDEX_NAME,
        "tickets",
        ["requester", "asset_id", sa.text("created_at DESC")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="tickets")
