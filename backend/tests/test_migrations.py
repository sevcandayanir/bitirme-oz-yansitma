"""Migration'lar ayrı bir veritabanında sıfırdan uygulanabilmeli ve geri alınabilmeli."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app.core.db import Base
from tests.conftest import TEST_DATABASE_URL, alembic_config, ensure_database

MIGRATION_DB_URL = make_url(TEST_DATABASE_URL).set(database="app_migration_test")
MIGRATION_DB = MIGRATION_DB_URL.render_as_string(hide_password=False)


def test_upgrade_downgrade_upgrade():
    ensure_database(MIGRATION_DB)
    config = alembic_config(MIGRATION_DB)

    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


def test_models_match_migrations():
    """Modelde değişiklik yapılıp migration yazılmadıysa bu test başarısız olur."""
    ensure_database(MIGRATION_DB)
    command.upgrade(alembic_config(MIGRATION_DB), "head")
    engine = create_engine(MIGRATION_DB)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()

    # conversations.listening_mode kodda yok (2026-12-30); sütunu silen migration, PR 25'inkiyle
    # çatallanmasın diye o birleşince eklenecek. O gün bu ayıklama da silinir.
    unused = ("remove_column", "listening_mode")
    assert [d for d in diff if (d[0], getattr(d[-1], "name", None)) != unused] == []
