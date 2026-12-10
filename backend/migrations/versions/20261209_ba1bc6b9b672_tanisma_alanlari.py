"""Profil: tanışma ekranı alanları (beklenti, tercih edilen tarz, güvenilen kişi).

Revision ID: ba1bc6b9b672
Revises: 1c9e1619f834
Create Date: 2026-12-09 16:44:24.863272

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ba1bc6b9b672"
down_revision: str | None = "1c9e1619f834"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("goals", sa.Text(), nullable=True))
    op.add_column("profiles", sa.Column("preferred_style", sa.String(length=20), nullable=True))
    op.add_column("profiles", sa.Column("has_trusted_person", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("profiles", "has_trusted_person")
    op.drop_column("profiles", "preferred_style")
    op.drop_column("profiles", "goals")
