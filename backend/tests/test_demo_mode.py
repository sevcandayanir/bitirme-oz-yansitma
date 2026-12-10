"""Süreç paneli (demo modu): karar izi yalnızca DEMO_MODE açıkken görünür."""

import pytest

from app.core.config import Settings, get_settings
from tests.conftest import register


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def exchange(client, headers, content="Merhaba"):
    conversation_id = client.post("/conversations", json={}, headers=headers).json()["id"]
    reply = client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    ).json()
    return conversation_id, reply


def trace_url(conversation_id, message_id):
    return f"/conversations/{conversation_id}/messages/{message_id}/trace"


def test_demo_mode_is_off_by_default(client, auth_headers):
    assert client.get("/conversations/demo-mode", headers=auth_headers).json() == {
        "demo_mode": False
    }


def test_trace_is_hidden_when_demo_mode_is_off(client, auth_headers):
    conversation_id, reply = exchange(client, auth_headers)

    url = trace_url(conversation_id, reply["assistant_message"]["id"])
    assert client.get(url, headers=auth_headers).status_code == 404


def test_trace_is_returned_in_demo_mode(client, auth_headers, demo):
    conversation_id, reply = exchange(client, auth_headers, "ölmek istiyorum")

    response = client.get(
        trace_url(conversation_id, reply["assistant_message"]["id"]), headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json()["risk"]["level"] == "high"
    assert response.json()["llm"]["called"] is False


def test_user_message_has_no_trace(client, auth_headers, demo):
    conversation_id, reply = exchange(client, auth_headers)

    url = trace_url(conversation_id, reply["user_message"]["id"])
    assert client.get(url, headers=auth_headers).status_code == 404


def test_other_users_trace_is_hidden(client, auth_headers, demo):
    conversation_id, reply = exchange(client, auth_headers)
    other = {"Authorization": f"Bearer {register(client, 'baskasi').json()['access_token']}"}

    url = trace_url(conversation_id, reply["assistant_message"]["id"])
    assert client.get(url, headers=other).status_code == 404


def test_demo_mode_cannot_run_in_production():
    settings = Settings(environment="production", jwt_secret="gercek-gizli-anahtar", demo_mode=True)

    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        settings.validate_for_production()
