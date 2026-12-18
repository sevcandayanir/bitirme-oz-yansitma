"""BDT esinli yansıtma adımı (PR A): bdt_phase, bdt_turns, bdt_asked.

Revision ID: 6a4c2e8f1b37
Revises: 3e7a9c5d1b24
Create Date: 2026-12-19 00:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6a4c2e8f1b37"
down_revision: str | None = "3e7a9c5d1b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("bdt_phase", sa.String(length=20), server_default="anlama", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("bdt_turns", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("bdt_asked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_conversations_bdt_phase"),
        "conversations",
        "bdt_phase IN ('anlama', 'onay', 'dusunce', 'inceleme', 'adim')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_conversations_bdt_phase"), "conversations", type_="check")
    op.drop_column("conversations", "bdt_asked")
    op.drop_column("conversations", "bdt_turns")
    op.drop_column("conversations", "bdt_phase")
