import pytest

from tests.conftest import VALID_CONSENTS


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/me"),
        ("delete", "/me"),
        ("get", "/me/profile"),
        ("put", "/me/profile"),
        ("get", "/me/consents"),
        ("post", "/me/consents"),
    ],
)
def test_endpoints_require_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_invalid_token_is_rejected(client):
    response = client.get("/me", headers={"Authorization": "Bearer gecersiz"})

    assert response.status_code == 401


def test_read_me(client, auth_headers):
    response = client.get("/me", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["nickname"] == "mavi_kus"
    assert "password_hash" not in response.json()


def test_profile_is_empty_by_default(client, auth_headers):
    response = client.get("/me/profile", headers=auth_headers)

    assert response.status_code == 200
    assert all(value is None for value in response.json().values())


def test_update_profile_and_read_back(client, auth_headers):
    profile = {"age_range": "25-34", "education_occupation": "Öğrenci", "stated_concerns": "Sınav"}

    updated = client.put("/me/profile", json=profile, headers=auth_headers)
    read = client.get("/me/profile", headers=auth_headers)

    assert updated.status_code == 200
    assert read.json()["age_range"] == "25-34"
    assert read.json()["education_occupation"] == "Öğrenci"
    assert read.json()["marital_status"] is None


def test_profile_put_replaces_and_clears_fields(client, auth_headers):
    client.put("/me/profile", json={"marital_status": "Evli"}, headers=auth_headers)

    client.put("/me/profile", json={"marital_status": "   "}, headers=auth_headers)

    assert client.get("/me/profile", headers=auth_headers).json()["marital_status"] is None


def test_profile_rejects_exact_age(client, auth_headers):
    response = client.put("/me/profile", json={"age_range": "27"}, headers=auth_headers)

    assert response.status_code == 422


def test_consents_listed_after_register(client, auth_headers):
    response = client.get("/me/consents", headers=auth_headers)

    assert sorted(c["consent_type"] for c in response.json()) == sorted(VALID_CONSENTS)


def test_accept_consent_again_adds_record(client, auth_headers):
    response = client.post(
        "/me/consents", json={"consent_type": "veri_isleme"}, headers=auth_headers
    )

    assert response.status_code == 201
    assert len(client.get("/me/consents", headers=auth_headers).json()) == 4


def test_unknown_consent_type_is_rejected(client, auth_headers):
    response = client.post("/me/consents", json={"consent_type": "baska"}, headers=auth_headers)

    assert response.status_code == 422
