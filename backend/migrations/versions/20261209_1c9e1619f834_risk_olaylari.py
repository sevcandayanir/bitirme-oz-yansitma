"""Risk olayları tablosu (Aşama 4): mesaj metni tutulmaz.

Revision ID: 1c9e1619f834
Revises: 849cec2c1fcd
Create Date: 2026-12-09 15:34:49.445117

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1c9e1619f834"
down_revision: str | None = "849cec2c1fcd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "risk_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("signals", sa.ARRAY(sa.String(length=50)), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "level IN ('low', 'medium', 'high', 'critical')", name=op.f("ck_risk_events_level")
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("fk_risk_events_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_risk_events_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_events")),
        sa.UniqueConstraint("message_id", name=op.f("uq_risk_events_message_id")),
    )
    op.create_index(op.f("ix_risk_events_user_id"), "risk_events", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_risk_events_user_id"), table_name="risk_events")
    op.drop_table("risk_events")
