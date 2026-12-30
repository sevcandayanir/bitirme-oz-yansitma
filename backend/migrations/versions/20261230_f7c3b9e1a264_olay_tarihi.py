"""Profil: yakın dönem olayının yazıldığı tarih.

Revision ID: f7c3b9e1a264
Revises: e2a6d4b8f915
Create Date: 2026-12-30 19:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f7c3b9e1a264"
down_revision: str | None = "e2a6d4b8f915"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles", sa.Column("important_events_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("profiles", "important_events_at")
