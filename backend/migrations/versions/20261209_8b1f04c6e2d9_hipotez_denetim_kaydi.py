"""Hipotez denetim kaydı, doğrulama sorusu ilişkisi ve dinleme modu (Aşama 6 revizyonu).

Revision ID: 8b1f04c6e2d9
Revises: 5d7e2a91c4b3
Create Date: 2026-12-09 18:30:10.903127

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8b1f04c6e2d9"
down_revision: str | None = "5d7e2a91c4b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hypothesis_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("hypothesis_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.String(length=20), nullable=False),
        sa.Column("answer", sa.String(length=20), nullable=True),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=True),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("related_message_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event IN ('onerildi', 'soruldu', 'cevap', 'ret', 'yok_sayildi')",
            name=op.f("ck_hypothesis_events_event"),
        ),
        sa.ForeignKeyConstraint(
            ["hypothesis_id"],
            ["hypotheses.id"],
            name=op.f("fk_hypothesis_events_hypothesis_id_hypotheses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("fk_hypothesis_events_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["related_message_id"],
            ["messages.id"],
            name=op.f("fk_hypothesis_events_related_message_id_messages"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hypothesis_events")),
    )
    op.create_index(
        op.f("ix_hypothesis_events_hypothesis_id"),
        "hypothesis_events",
        ["hypothesis_id"],
        unique=False,
    )
    op.add_column(
        "conversations",
        sa.Column("listening_mode", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("hypotheses", sa.Column("asked_message_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_hypotheses_asked_message_id_messages"),
        "hypotheses",
        "messages",
        ["asked_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_hypotheses_asked_message_id_messages"), "hypotheses", type_="foreignkey"
    )
    op.drop_column("hypotheses", "asked_message_id")
    op.drop_column("conversations", "listening_mode")
    op.drop_index(op.f("ix_hypothesis_events_hypothesis_id"), table_name="hypothesis_events")
    op.drop_table("hypothesis_events")
