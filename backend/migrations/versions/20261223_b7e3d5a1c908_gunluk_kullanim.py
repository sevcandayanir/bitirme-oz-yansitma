"""Günlük sohbet sınırı: daily_usage tablosu ve messages.kind için 'limit' değeri.

Revision ID: b7e3d5a1c908
Revises: 9d2b7c4e5a18
Create Date: 2026-12-23 11:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e3d5a1c908"
down_revision: str | None = "9d2b7c4e5a18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_usage",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active_seconds", sa.Integer(), server_default="0", nullable=False),
        sa.Column("messages", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_daily_usage_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_daily_usage")),
    )
    op.drop_constraint(op.f("ck_messages_kind"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_kind"), "messages", "kind IN ('normal', 'safety', 'fallback', 'limit')"
    )


def downgrade() -> None:
    # 'limit' eski şemada yok; sabit kapanış metinleri en yakın türe (yedek metin) çevrilir.
    op.execute("UPDATE messages SET kind = 'fallback' WHERE kind = 'limit'")
    op.drop_constraint(op.f("ck_messages_kind"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_kind"), "messages", "kind IN ('normal', 'safety', 'fallback')"
    )
    op.drop_table("daily_usage")
