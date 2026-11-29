"""index tickets by requester and optional status (ADR-0155).

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "idx_tickets_requester_created",
        "tickets",
        ["requester", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_tickets_requester_status_created",
        "tickets",
        ["requester", "status", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_tickets_requester_status_created", table_name="tickets")
    op.drop_index("idx_tickets_requester_created", table_name="tickets")
