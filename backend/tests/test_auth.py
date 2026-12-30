import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.users.login_limit import LoginLimiter
from app.users.models import Consent, User
from tests.conftest import VALID_CONSENTS, register


def test_register_returns_token_and_stores_hashed_password(client, db):
    response = register(client)

    assert response.status_code == 201
    assert response.json()["token_type"] == "bearer"
    user = db.scalar(select(User).where(User.nickname == "mavi_kus"))
    assert user is not None
    assert user.password_hash != "guvenli-parola"


def test_register_records_all_consents_with_version(client, db):
    register(client)

    consents = db.scalars(select(Consent)).all()
    assert sorted(c.consent_type for c in consents) == sorted(VALID_CONSENTS)
    assert all(c.version for c in consents)


@pytest.mark.parametrize("missing", VALID_CONSENTS)
def test_register_requires_every_consent(client, missing):
    consents = [c for c in VALID_CONSENTS if c != missing]

    response = client.post(
        "/auth/register",
        json={"nickname": "mavi_kus", "password": "guvenli-parola", "accepted_consents": consents},
    )

    assert response.status_code == 422


@pytest.mark.parametrize("nickname", ["ab", "a" * 31, "boşluk var", "kötü@ad", ""])
def test_register_rejects_invalid_nickname(client, nickname):
    assert register(client, nickname=nickname).status_code == 422


def test_register_accepts_turkish_characters(client):
    assert register(client, nickname="Çiğdem_Şükrü").status_code == 201


def test_register_rejects_short_password(client):
    assert register(client, password="kisa").status_code == 422


def test_register_rejects_taken_nickname(client):
    register(client)

    response = register(client, password="baska-parola")

    assert response.status_code == 409


def test_login_with_correct_password(client):
    register(client)

    response = client.post(
        "/auth/login", json={"nickname": "mavi_kus", "password": "guvenli-parola"}
    )

    assert response.status_code == 200
    assert response.json()["access_token"]


def test_login_errors_do_not_reveal_which_field_is_wrong(client):
    register(client)

    wrong_password = client.post(
        "/auth/login", json={"nickname": "mavi_kus", "password": "yanlis-parola"}
    )
    unknown_user = client.post(
        "/auth/login", json={"nickname": "olmayan", "password": "guvenli-parola"}
    )

    assert wrong_password.status_code == unknown_user.status_code == 401
    assert wrong_password.json() == unknown_user.json()


def login(client, nickname="mavi_kus", password="guvenli-parola"):
    return client.post("/auth/login", json={"nickname": nickname, "password": password})


@pytest.mark.parametrize("nickname", ["mavi_kus", "olmayan"])
def test_too_many_wrong_passwords_lock_login(client, nickname):
    register(client)
    register(client, nickname="baska_biri")

    codes = [login(client, nickname, "yanlis-parola").status_code for _ in range(6)]

    assert codes == [401] * 5 + [429]
    assert login(client, nickname).status_code == 429  # doğru parola da beklemeyi kaldırmaz
    assert "15 dakika" in login(client, nickname).json()["detail"]
    assert login(client, "baska_biri").status_code == 200


def test_successful_login_resets_failures(client):
    register(client)

    for _ in range(3):
        for _ in range(4):
            assert login(client, password="yanlis-parola").status_code == 401
        assert login(client).status_code == 200


def test_login_lock_expires():
    now = [0.0]
    limiter = LoginLimiter(2, 60, clock=lambda: now[0])

    assert [limiter.try_acquire("a") for _ in range(3)] == [True, True, False]
    now[0] = 61
    assert limiter.try_acquire("a")


def test_privacy_info_names_provider_and_controller(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(get_settings(), "data_controller", "Örnek Kişi")

    response = client.get("/auth/privacy")

    assert response.status_code == 200
    assert response.json() == {"provider": "openai", "controller": "Örnek Kişi", "contact": ""}
