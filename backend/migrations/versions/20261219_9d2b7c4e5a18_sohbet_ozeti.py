"""Sohbetler arası onaylı özet (PR B): profiles.memory_opt_in, memory_summary;
conversations.summarized.

Revision ID: 9d2b7c4e5a18
Revises: 6a4c2e8f1b37
Create Date: 2026-12-19 01:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9d2b7c4e5a18"
down_revision: str | None = "6a4c2e8f1b37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column("memory_opt_in", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("profiles", sa.Column("memory_summary", sa.Text(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("summarized", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("conversations", "summarized")
    op.drop_column("profiles", "memory_summary")
    op.drop_column("profiles", "memory_opt_in")
