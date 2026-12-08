import logging

import pytest
from sqlalchemy import select

from app.orchestrator.models import PipelineTrace
from tests.conftest import register


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


def test_create_and_list_conversations(client, auth_headers):
    client.post("/conversations", json={"title": "İlk"}, headers=auth_headers)

    response = client.get("/conversations", headers=auth_headers)

    assert response.status_code == 200
    assert [c["title"] for c in response.json()] == ["İlk"]


def test_conversation_endpoints_require_login(client):
    assert client.get("/conversations").status_code == 401
    assert client.post("/conversations", json={}).status_code == 401


def test_other_users_conversation_is_hidden(client, conversation_id):
    other = {"Authorization": f"Bearer {register(client, 'baskasi').json()['access_token']}"}

    assert (
        client.get(f"/conversations/{conversation_id}/messages", headers=other).status_code == 404
    )
    assert send(client, other, conversation_id, "merhaba").status_code == 404


def test_normal_message_gets_llm_reply(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = ["Bu düşünceyi destekleyen kanıtlar neler?"]

    response = send(client, auth_headers, conversation_id, "Kendimi başarısız hissediyorum")

    assert response.status_code == 201
    reply = response.json()["assistant_message"]
    assert reply["content"] == "Bu düşünceyi destekleyen kanıtlar neler?"
    assert reply["kind"] == "normal"
    trace = db.scalar(select(PipelineTrace)).data
    assert trace["risk"]["matched"] is False
    assert trace["llm"]["called"] is True
    assert trace["llm"]["provider"] == "fake"


def test_system_prompt_is_sent_to_llm(client, auth_headers, conversation_id, fake_llm):
    send(client, auth_headers, conversation_id, "Merhaba")

    system, history = fake_llm.calls[0]
    assert "yapay zekâ" in system
    assert history[-1].content == "Merhaba"


def test_crisis_message_skips_llm_and_returns_safety_text(
    client, auth_headers, conversation_id, fake_llm, db
):
    response = send(client, auth_headers, conversation_id, "Artık yaşamak istemiyorum")

    reply = response.json()["assistant_message"]
    assert reply["kind"] == "safety"
    assert "112" in reply["content"]
    assert fake_llm.calls == []
    trace = db.scalar(select(PipelineTrace)).data
    assert trace["risk"] == {"source": "lexicon", "matched": True, "categories": ["intihar"]}
    assert trace["llm"]["called"] is False


def test_llm_failure_returns_fallback(client, auth_headers, conversation_id, fake_llm):
    fake_llm.fail = True

    response = send(client, auth_headers, conversation_id, "Merhaba")

    assert response.status_code == 201
    assert response.json()["assistant_message"]["kind"] == "fallback"
    assert "112" in response.json()["assistant_message"]["content"]


def test_history_is_ordered_and_excludes_safety_messages(
    client, auth_headers, conversation_id, fake_llm
):
    fake_llm.replies = ["cevap 1", "cevap 2"]
    send(client, auth_headers, conversation_id, "ilk mesaj")
    send(client, auth_headers, conversation_id, "ölmek istiyorum")
    send(client, auth_headers, conversation_id, "son mesaj")

    _, history = fake_llm.calls[-1]
    assert [m.content for m in history] == ["ilk mesaj", "cevap 1", "ölmek istiyorum", "son mesaj"]
    assert all("112" not in m.content for m in history)


def test_history_is_limited(client, auth_headers, conversation_id, fake_llm, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "chat_history_limit", 3)
    for i in range(4):
        send(client, auth_headers, conversation_id, f"mesaj {i}")

    _, history = fake_llm.calls[-1]
    assert len(history) == 3
    assert history[-1].content == "mesaj 3"


def test_messages_are_listed_in_order(client, auth_headers, conversation_id, fake_llm):
    fake_llm.replies = ["yanıt"]
    send(client, auth_headers, conversation_id, "soru")

    messages = client.get(f"/conversations/{conversation_id}/messages", headers=auth_headers)

    assert [(m["role"], m["content"]) for m in messages.json()] == [
        ("user", "soru"),
        ("assistant", "yanıt"),
    ]


@pytest.mark.parametrize("content", ["", "   ", "x" * 4001])
def test_invalid_message_is_rejected(client, auth_headers, conversation_id, content):
    assert send(client, auth_headers, conversation_id, content).status_code == 422


def test_message_content_is_not_logged(client, auth_headers, conversation_id, fake_llm, caplog):
    fake_llm.fail = True  # hata yolunda da içerik log'a düşmemeli
    caplog.set_level(logging.DEBUG)

    send(client, auth_headers, conversation_id, "çok özel bir sırrım var")
    send(client, auth_headers, conversation_id, "ölmek istiyorum")

    assert "sırrım" not in caplog.text
    assert "ölmek" not in caplog.text
