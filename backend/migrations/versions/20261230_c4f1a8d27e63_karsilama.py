"""Yeni sohbet karşılaması: conversations.topic ve messages.kind için 'greeting' değeri.

Revision ID: c4f1a8d27e63
Revises: b7e3d5a1c908
Create Date: 2026-12-30 11:20:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4f1a8d27e63"
down_revision: str | None = "b7e3d5a1c908"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("topic", sa.String(length=100), nullable=True))
    op.drop_constraint(op.f("ck_messages_kind"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_kind"),
        "messages",
        "kind IN ('normal', 'safety', 'fallback', 'limit', 'greeting')",
    )


def downgrade() -> None:
    # Karşılama eski şemada yok; konu adı içerebileceği için başka türe çevrilmez, silinir.
    op.execute("DELETE FROM messages WHERE kind = 'greeting'")
    op.drop_constraint(op.f("ck_messages_kind"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_kind"), "messages", "kind IN ('normal', 'safety', 'fallback', 'limit')"
    )
    op.drop_column("conversations", "topic")
