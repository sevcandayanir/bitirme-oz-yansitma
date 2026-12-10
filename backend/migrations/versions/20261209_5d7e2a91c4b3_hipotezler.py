"""Hipotez tablosu (Aşama 6 revizyonu): dayanak mesajı ve doğrulanma durumu, metin tutulmaz.

Revision ID: 5d7e2a91c4b3
Revises: ba1bc6b9b672
Create Date: 2026-12-09 17:58:31.120914

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5d7e2a91c4b3"
down_revision: str | None = "ba1bc6b9b672"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hypotheses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("source_message_id", sa.Uuid(), nullable=False),
        sa.Column("mechanism", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("status_message_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('dogrulanmamis', 'dogrulandi', 'reddedildi')",
            name=op.f("ck_hypotheses_status"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_hypotheses_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_message_id"],
            ["messages.id"],
            name=op.f("fk_hypotheses_source_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["status_message_id"],
            ["messages.id"],
            name=op.f("fk_hypotheses_status_message_id_messages"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hypotheses")),
        sa.UniqueConstraint(
            "conversation_id", "mechanism", name=op.f("uq_hypotheses_conversation_id")
        ),
    )
    op.create_index(
        op.f("ix_hypotheses_conversation_id"), "hypotheses", ["conversation_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_hypotheses_conversation_id"), table_name="hypotheses")
    op.drop_table("hypotheses")
