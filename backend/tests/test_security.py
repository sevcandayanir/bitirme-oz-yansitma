import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_is_not_plain_text_and_verifies():
    hashed = hash_password("guvenli-parola")

    assert "guvenli-parola" not in hashed
    assert verify_password("guvenli-parola", hashed)
    assert not verify_password("yanlis-parola", hashed)


def test_same_password_gets_different_hashes():
    assert hash_password("guvenli-parola") != hash_password("guvenli-parola")


def test_verify_password_rejects_broken_hash():
    assert not verify_password("guvenli-parola", "bozuk-ozet")


def test_token_round_trip():
    user_id = uuid.uuid4()

    assert decode_access_token(create_access_token(user_id)) == user_id


def test_tampered_token_is_rejected():
    token = create_access_token(uuid.uuid4())

    assert decode_access_token(token[:-2] + "xx") is None


def test_token_signed_with_other_key_is_rejected():
    token = jwt.encode({"sub": str(uuid.uuid4())}, "baska-anahtar", algorithm="HS256")

    assert decode_access_token(token) is None


def test_expired_token_is_rejected():
    settings = get_settings()
    past = datetime.now(UTC) - timedelta(minutes=5)
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": past}, settings.jwt_secret, algorithm="HS256"
    )

    assert decode_access_token(token) is None
