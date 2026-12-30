"""Profil: kısa tanışma testinin beş yanıtı.

Revision ID: e2a6d4b8f915
Revises: b7e3d5a1c908
Create Date: 2026-12-30 13:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2a6d4b8f915"
# PR 25 de b7e3d5a1c908'den ayrılıyor. O önce birleşirse burası "c4f1a8d27e63" yapılmalı.
down_revision: str | None = "b7e3d5a1c908"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("test_hard_day", "test_stuck", "test_deciding", "test_sharing", "test_explaining")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column("profiles", sa.Column(name, sa.String(length=20), nullable=True))


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("profiles", name)
