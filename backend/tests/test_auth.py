import pytest
from sqlalchemy import select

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
