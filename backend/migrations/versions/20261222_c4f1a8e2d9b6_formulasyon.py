"""Vaka formülasyonu (F1, gözlem modu): formulations ve formulation_items tabloları.

Revision ID: c4f1a8e2d9b6
Revises: 9d2b7c4e5a18
Create Date: 2026-12-22 12:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4f1a8e2d9b6"
down_revision: str | None = "9d2b7c4e5a18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "formulation_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("problem_id", sa.Uuid(), nullable=True),
        sa.Column("text", sa.String(length=120), nullable=True),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source_message_id", sa.Uuid(), nullable=False),
        sa.Column("status_message_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('sorun', 'dongu', 'hedef', 'deneme')",
            name=op.f("ck_formulation_items_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('onerildi', 'onaylandi', 'reddedildi', 'kapandi', 'taslak', 'secildi',"
            " 'konusuldu', 'cevap_yok')",
            name=op.f("ck_formulation_items_status"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_formulation_items_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["problem_id"],
            ["formulation_items.id"],
            name=op.f("fk_formulation_items_problem_id_formulation_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_message_id"],
            ["messages.id"],
            name=op.f("fk_formulation_items_source_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["status_message_id"],
            ["messages.id"],
            name=op.f("fk_formulation_items_status_message_id_messages"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_formulation_items")),
    )
    op.create_index(
        op.f("ix_formulation_items_conversation_id"),
        "formulation_items",
        ["conversation_id"],
        unique=False,
    )
    op.create_table(
        "formulations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("active_problem_id", sa.Uuid(), nullable=True),
        sa.Column("technique", sa.String(length=30), nullable=True),
        sa.Column("step", sa.String(length=30), nullable=True),
        sa.Column("step_turns", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["active_problem_id"],
            ["formulation_items.id"],
            name=op.f("fk_formulations_active_problem_id_formulation_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_formulations_conversation_id_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_formulations")),
        sa.UniqueConstraint("conversation_id", name=op.f("uq_formulations_conversation_id")),
    )


def downgrade() -> None:
    op.drop_table("formulations")
    op.drop_index(op.f("ix_formulation_items_conversation_id"), table_name="formulation_items")
    op.drop_table("formulation_items")
