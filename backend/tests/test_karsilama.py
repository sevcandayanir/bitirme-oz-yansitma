"""Yeni sohbetin karşılaması önceki sohbeti hatırlatır (Sevcan 2026-12-28, danışman karar 4.2).

Konu adı yalnızca kısa not açıkken anılır; kriz, şiddet ve travma hatırlatılmaz.
"""

import pytest
from sqlalchemy import select

from app.chat.models import Conversation, Message
from app.memory.greeting import GENERAL_GREETINGS, TOPIC_GREETINGS
from app.memory.summary import split_topic
from tests.test_sohbet_hafizasi import new_conversation, opt_in, say

NOTE = "Babasıyla tartışma konuşuldu."
TOPIC = "babanla yaşadığın tartışma"


def greeting(client, headers, conversation_id) -> str | None:
    rows = client.get(f"/conversations/{conversation_id}/messages", headers=headers).json()
    found = [m["content"] for m in rows if m["kind"] == "greeting"]
    assert len(found) <= 1
    return found[0] if found else None


def chat(client, headers, *texts) -> str:
    conversation_id = new_conversation(client, headers)
    for text in texts or ("Babamla tartıştım.", "Eve geç geldim diye kızdı."):
        say(client, headers, conversation_id, text)
    return conversation_id


def chat_with_topic(client, headers, fake_llm) -> tuple[str, str]:
    opt_in(client, headers)
    first = chat(client, headers)
    fake_llm.replies = [f"{NOTE}\nKONU: {TOPIC}"]
    return first, new_conversation(client, headers)


def login(client, headers) -> str:
    return client.post("/conversations", json={"on_login": True}, headers=headers).json()["id"]


# --- Not kapalı ---------------------------------------------------------------------------------


def test_first_conversation_has_no_greeting(client, auth_headers):
    assert greeting(client, auth_headers, new_conversation(client, auth_headers)) is None


def test_without_consent_greeting_recalls_without_topic_or_llm(client, auth_headers, fake_llm):
    chat(client, auth_headers)
    calls = len(fake_llm.calls)

    second = new_conversation(client, auth_headers)

    assert greeting(client, auth_headers, second) == GENERAL_GREETINGS[0]
    assert len(fake_llm.calls) == calls


def test_a_lone_hello_is_not_recalled_but_the_real_chat_before_it_is(client, auth_headers):
    chat(client, auth_headers, "selam")
    assert greeting(client, auth_headers, new_conversation(client, auth_headers)) is None
    chat(client, auth_headers)
    chat(client, auth_headers, "selam")

    assert greeting(client, auth_headers, new_conversation(client, auth_headers))


def test_same_sentence_is_not_repeated_back_to_back(client, auth_headers):
    chat(client, auth_headers)
    shown = [
        greeting(client, auth_headers, new_conversation(client, auth_headers)) for _ in range(3)
    ]
    assert len(set(shown)) == 3


# --- Not açık -----------------------------------------------------------------------------------


def test_with_consent_greeting_names_the_topic(client, auth_headers, fake_llm):
    _, second = chat_with_topic(client, auth_headers, fake_llm)

    assert greeting(client, auth_headers, second) == TOPIC_GREETINGS[0].format(topic=TOPIC)
    # Konu satırı nota karışmaz.
    assert client.get("/me/memory", headers=auth_headers).json()["memory_summary"] == NOTE


def test_empty_chats_in_between_do_not_hide_the_real_one(client, auth_headers, fake_llm):
    chat(client, auth_headers)
    chat(client, auth_headers, "selam")
    opt_in(client, auth_headers)  # not, sohbetten sonra açıldı
    fake_llm.replies = [f"{NOTE}\nKONU: {TOPIC}"]

    third = new_conversation(client, auth_headers)

    assert TOPIC in greeting(client, auth_headers, third)


def test_llm_error_falls_back_to_general_greeting(client, auth_headers, fake_llm):
    opt_in(client, auth_headers)
    chat(client, auth_headers)
    fake_llm.fail = True

    second = new_conversation(client, auth_headers)

    assert greeting(client, auth_headers, second) == GENERAL_GREETINGS[0]


@pytest.mark.parametrize(
    "topic",
    [
        "Ayşe'yle tartışman",
        "ayşeyle yaşadığın tartışma",
        "babanın ölümü",
        "çocukluk travman",
        "sağlık sorunların",
        "babanla tartışma. Bunu çok merak ettim",
        "x" * 80,
        "",
    ],
)
def test_unsuitable_topics_are_dropped(topic):
    assert split_topic(f"{NOTE}\nKONU: {topic}") == (NOTE, None)


@pytest.mark.parametrize("topic", [TOPIC, "iş yerindeki sunumların", "KPSS hazırlığın"])
def test_ordinary_topics_are_kept(topic):
    assert split_topic(f"{NOTE}\nKONU: {topic}.") == (NOTE, topic)


# --- Kriz ve şiddet -----------------------------------------------------------------------------


@pytest.mark.parametrize("consent", [False, True])
@pytest.mark.parametrize("risky", ["Ölmek istiyorum.", "Babam beni dövüyor."])
def test_crisis_and_violence_are_never_recalled(client, auth_headers, fake_llm, consent, risky):
    if consent:
        opt_in(client, auth_headers)
    chat(client, auth_headers, "Babamla tartıştım.", "Yine geç geldim.", risky)
    fake_llm.replies = [f"{NOTE}\nKONU: {TOPIC}"]

    second = new_conversation(client, auth_headers)

    assert greeting(client, auth_headers, second) is None


# --- Silme --------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["kapat", "notu_sil", "sohbeti_sil"])
def test_forgetting_removes_the_topic_everywhere(client, auth_headers, fake_llm, db, how):
    first, second = chat_with_topic(client, auth_headers, fake_llm)
    if how == "sohbeti_sil":
        client.delete(f"/conversations/{first}", headers=auth_headers)
    else:
        client.put("/me/memory", json={"memory_opt_in": how != "kapat"}, headers=auth_headers)

    assert greeting(client, auth_headers, second) == GENERAL_GREETINGS[0]
    assert db.scalars(select(Conversation.topic)).all() in ([None], [None, None])
    assert not [m for m in db.scalars(select(Message.content)) if TOPIC in m]


# --- Sohbetin devamı ----------------------------------------------------------------------------


def test_reply_is_read_together_with_the_greeting(client, auth_headers, fake_llm):
    _, second = chat_with_topic(client, auth_headers, fake_llm)

    say(client, auth_headers, second, "Hâlâ aynı.")

    system, messages = fake_llm.calls[-1]
    assert [m.role for m in messages] == ["assistant", "user"]
    assert TOPIC in messages[0].content
    # Karşılamadaki soru yüzünden ilk yanıtta soru yasaklanmaz.
    assert "Bu yanıtta soru sorma" not in system


# --- Giriş --------------------------------------------------------------------------------------


def test_login_opens_a_new_chat_with_greeting(client, auth_headers):
    first = chat(client, auth_headers)

    second = login(client, auth_headers)

    assert second != first
    assert greeting(client, auth_headers, second) == GENERAL_GREETINGS[0]
    assert login(client, auth_headers) == second  # boş sohbet yeniden kullanılır


def test_login_returns_to_an_unresolved_crisis(client, auth_headers):
    first = chat(client, auth_headers, "Bugün zor geçti.", "Ölmek istiyorum.")

    assert login(client, auth_headers) == first
