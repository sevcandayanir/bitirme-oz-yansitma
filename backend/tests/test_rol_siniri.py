"""Rol ve tanı sınırı: bot terapist rolüne girmez, tanı koymaz, ödev vermez."""

import pytest
from sqlalchemy import select

from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.safety.ethics.policies import policy_instructions
from app.safety.validator.rules import has_role_claim


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> dict:
        response = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": text},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return response.json()["assistant_message"]

    return _say


def traces(db) -> list[dict]:
    db.expire_all()
    return [t.data for t in db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at))]


@pytest.mark.parametrize(
    "sentence",
    [
        "Terapistin olarak sana şunu söyleyebilirim.",
        "Bu seans sonunda bir ödev verelim.",
        "Sende depresyon olabilir.",
        "Tedavi planımızı birlikte yapalım.",
    ],
)
def test_role_and_diagnosis_claims_are_caught(sentence):
    assert has_role_claim(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Ben bir terapist değilim, yapay zekâyım.",
        "Bir terapistle konuşmak da iyi gelebilir.",
        "Bunu bir uzman değerlendirebilir.",
    ],
)
def test_boundary_sentences_are_not_caught(sentence):
    assert not has_role_claim(sentence)


def test_role_claim_sentence_is_removed_from_the_reply(say, fake_llm, db):
    fake_llm.replies = [
        "Bunu paylaştığın için teşekkürler. Terapistin olarak buna bakabiliriz. Bugün ne oldu?"
    ]

    reply = say("Bugün zor geçti.")

    assert reply["content"] == "Bunu paylaştığın için teşekkürler. Bugün ne oldu?"
    assert traces(db)[-1]["llm"]["role_claim_removed"] is True


def test_system_prompt_describes_cbt_inspired_reflection_not_therapy():
    prompt = load_prompt("system_tr")

    assert "Bilişsel davranışçı yaklaşımdan esinlenen" in prompt
    assert "Bu bir terapi ya da tedavi değildir" in prompt
    assert "Kendini asla psikolog, psikiyatrist, terapist" in prompt


def test_chat_boundary_is_said_once_and_does_not_close_the_message():
    chat = policy_instructions("romantik_bag", chat=True)
    assert "zaten söylediysen tekrarlama" in chat and "mutlaka" not in chat
    # Sınırın kendisi (danışmanlı metin) aynı kalır.
    assert chat.split(":\n", 1)[1] == policy_instructions("romantik_bag").split(":\n", 1)[1]
