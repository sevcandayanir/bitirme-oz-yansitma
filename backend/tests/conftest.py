"""Test ortamı.

Testler gerçek bir PostgreSQL üzerinde çalışır (SQLite, PostgreSQL'e özgü özellikleri
taklit edemez). Varsayılan test veritabanı `app_test`'tir ve yoksa oluşturulur.
Adres TEST_DATABASE_URL ile değiştirilebilir.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://app:app@localhost:5432/app_test"
).replace("postgresql://", "postgresql+psycopg://", 1)
# Uygulama ve Alembic bu adresi kullansın diye, uygulama içe aktarılmadan önce ayarlanır.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Testler gerçek embedding modelini indirmez; kelime tabanlı sahte embedding kullanılır.
os.environ["EMBEDDING_PROVIDER"] = "fake"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, get_engine, get_session_factory  # noqa: E402
from app.knowledge.embeddings import get_embedder  # noqa: E402
from app.llm.factory import get_llm  # noqa: E402
from app.llm.fake import FakeLLM  # noqa: E402
from app.main import create_app  # noqa: E402

VALID_CONSENTS = ["bilgilendirme", "veri_isleme", "yas_beyani"]


def ensure_database(url: str) -> None:
    """Veritabanı yoksa sunucudaki `postgres` veritabanına bağlanıp oluşturur."""
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    admin.dispose()


def alembic_config(url: str) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    get_embedder.cache_clear()
    ensure_database(TEST_DATABASE_URL)
    command.upgrade(alembic_config(TEST_DATABASE_URL), "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
def db() -> Iterator[Session]:
    session = get_session_factory()()
    yield session
    session.close()


@pytest.fixture
def old_instructions(monkeypatch) -> None:
    """Yanıt talimatının eski metnini (REPLY_STAGE=0) sınayan testler için; aşama ayarıyla gider."""
    monkeypatch.setattr(get_settings(), "reply_stage", 0)


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(fake_llm: FakeLLM) -> TestClient:
    """Gerçek LLM yerine sahte LLM kullanan test istemcisi; testler ağa çıkmaz."""
    app = create_app()
    app.dependency_overrides[get_llm] = lambda: fake_llm
    return TestClient(app)


def register(client: TestClient, nickname: str = "mavi_kus", password: str = "guvenli-parola"):
    return client.post(
        "/auth/register",
        json={"nickname": nickname, "password": password, "accepted_consents": VALID_CONSENTS},
    )


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    token = register(client).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
