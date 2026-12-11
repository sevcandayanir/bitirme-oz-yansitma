"""Konuşma güvenlik durumu (Adım 2, D3): normal / akut / izleme, soru adımı, geçmiş risk.

Revision ID: 3e7a9c5d1b24
Revises: 8b1f04c6e2d9
Create Date: 2026-12-11 12:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3e7a9c5d1b24"
down_revision: str | None = "8b1f04c6e2d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("safety_state", sa.String(length=20), server_default="normal", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("safety_step", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("safety_quiet", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("past_risk", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_conversations_safety_state"),
        "conversations",
        "safety_state IN ('normal', 'akut', 'izleme')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_conversations_safety_state"), "conversations", type_="check")
    op.drop_column("conversations", "past_risk")
    op.drop_column("conversations", "safety_quiet")
    op.drop_column("conversations", "safety_step")
    op.drop_column("conversations", "safety_state")
