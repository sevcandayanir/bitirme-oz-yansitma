"""Konuşma notu (conversations.note): tercihler, itirazlar ve açık kalan konu.

Revision ID: d5b9f2a7c316
Revises: b7e3d5a1c908
Create Date: 2026-12-24 20:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d5b9f2a7c316"
down_revision: str | None = "b7e3d5a1c908"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("note", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("conversations", "note")
