"""Karşılama (PR 25) ile tanışma (PR 28) dallarını tek başta birleştirir.

c4f1a8d27e63'ün üst sürümü bilinçli olarak değiştirilmedi: PR 25'i birleşmeden önce çalıştırmış bir
veritabanı tanışma sütunlarını atlamadan güncellenir.

Revision ID: d5b2e7f0a419
Revises: c4f1a8d27e63, f7c3b9e1a264
Create Date: 2026-12-30 19:50:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "d5b2e7f0a419"
down_revision: tuple[str, str] = ("c4f1a8d27e63", "f7c3b9e1a264")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
