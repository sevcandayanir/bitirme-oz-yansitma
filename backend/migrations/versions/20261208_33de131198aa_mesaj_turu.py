"""Mesajlara tür sütunu: normal, safety (güvenlik akışı), fallback (yedek yanıt).

Revision ID: 33de131198aa
Revises: 65d261389fa9
Create Date: 2026-12-08 19:10:27.859631

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "33de131198aa"
down_revision: str | None = "65d261389fa9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("kind", sa.String(length=20), server_default="normal", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_messages_kind"), "messages", "kind IN ('normal', 'safety', 'fallback')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_messages_kind"), "messages", type_="check")
    op.drop_column("messages", "kind")
