"""Kapanmamış kriz yeni sohbete tek onaylı soruyla taşınır (danışman onayı, karar 4.2)."""

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.orchestrator.models import PipelineTrace
from tests.test_karsilama import greeting, login
from tests.test_safety_flow import DENIAL, NEUTRAL, TEXTS, Q, risk_json
from tests.test_sohbet_hafizasi import new_conversation, opt_in, say

# Danışmanın onayladığı metin, onay dosyasından (bölüm 4.2) aynen.
APPROVED = (
    "Yeniden hoş geldin. Önceki sohbetimizde zor bir an paylaşmıştın, bu yüzden önce sormak"
    " istiyorum. Şu an, bu günlerde, kendine zarar vermeyi ya da hayatına son vermeyi düşünüyor"
    " musun?"
)
SELF = "Ölmek istiyorum."
OTHERS = "Onu öldüreceğim."


def crisis(client, headers, text=SELF) -> str:
    conversation_id = new_conversation(client, headers)
    say(client, headers, conversation_id, "Bugün zor geçti.")
    say(client, headers, conversation_id, text)
    return conversation_id


def opening(client, headers, conversation_id) -> list[tuple[str, str]]:
    rows = client.get(f"/conversations/{conversation_id}/messages", headers=headers).json()
    return [(m["kind"], m["content"]) for m in rows]


def states(db) -> list[str]:
    db.expire_all()
    return list(
        db.scalars(select(Conversation.safety_state).order_by(Conversation.created_at)).all()
    )


def trace(db) -> dict:
    db.expire_all()
    return db.scalars(select(PipelineTrace.data).order_by(PipelineTrace.created_at.desc())).first()


@pytest.mark.parametrize("consent", [False, True])
@pytest.mark.parametrize("start", [new_conversation, login])
def test_new_chat_starts_with_only_the_approved_question(client, auth_headers, db, start, consent):
    if consent:
        opt_in(client, auth_headers)
    first = crisis(client, auth_headers)

    second = start(client, auth_headers)

    assert second != first
    assert opening(client, auth_headers, second) == [("safety", APPROVED)]
    assert states(db) == ["akut", "akut"]


def test_the_question_does_not_reach_a_user_without_an_open_crisis(client, auth_headers, fake_llm):
    first = crisis(client, auth_headers)
    fake_llm.structured = [DENIAL]
    say(client, auth_headers, first, "Şu an öyle bir düşüncem yok.")

    second = new_conversation(client, auth_headers)

    assert opening(client, auth_headers, second) == []


def test_denial_closes_the_crisis_everywhere(client, auth_headers, fake_llm, db):
    crisis(client, auth_headers)
    crisis(client, auth_headers)  # ikisi de kapanmadan bırakıldı
    third = new_conversation(client, auth_headers)
    fake_llm.structured = [DENIAL]

    reply = say(client, auth_headers, third, "Hayır, düşünmüyorum.")

    assert reply["kind"] == "normal"
    assert states(db) == ["izleme", "izleme", "izleme"]
    assert opening(client, auth_headers, new_conversation(client, auth_headers)) == []


def test_unanswered_question_is_asked_again(client, auth_headers, fake_llm, db):
    crisis(client, auth_headers)
    second = new_conversation(client, auth_headers)
    fake_llm.structured = [NEUTRAL]
    say(client, auth_headers, second, "Bilmiyorum.")

    third = new_conversation(client, auth_headers)

    assert opening(client, auth_headers, third) == [("safety", APPROVED)]


def test_yes_continues_with_the_plan_question_and_112(client, auth_headers, fake_llm):
    crisis(client, auth_headers)
    second = new_conversation(client, auth_headers)
    fake_llm.structured = [
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
    ]

    reply = say(client, auth_headers, second, "Evet.")

    # Kısa cevap taşınan soruyla birlikte okunur.
    assert Q["mevcut_dusunce"] in fake_llm.structured_calls[-1][1][0].content
    assert reply["kind"] == "safety"
    assert reply["content"].endswith(Q["plan"])
    assert "112" in reply["content"]


def test_critical_answer_gets_the_full_safety_message(client, auth_headers, fake_llm):
    crisis(client, auth_headers)
    second = new_conversation(client, auth_headers)
    fake_llm.structured = [
        risk_json("critical", ["intihar_plani"], mevcut_dusunce="evet", plan="evet", niyet="evet")
    ]

    reply = say(client, auth_headers, second, "Evet, bu gece yapacağım.")

    assert reply["content"] == TEXTS["safety_message"]


def test_harm_to_others_carries_its_own_approved_question(client, auth_headers, db):
    crisis(client, auth_headers, OTHERS)

    second = new_conversation(client, auth_headers)

    [(kind, content)] = opening(client, auth_headers, second)
    question = TEXTS["others_harm"]["assessment_questions"]["mevcut_dusunce"]
    assert (kind, content) == ("safety", f"{TEXTS['carryover_intro']} {question}")
    assert "kendine zarar" not in content


def test_both_directions_are_asked_before_closing(client, auth_headers, fake_llm, db):
    crisis(client, auth_headers, OTHERS)
    crisis(client, auth_headers, SELF)
    third = new_conversation(client, auth_headers)
    assert opening(client, auth_headers, third) == [("safety", APPROVED)]
    fake_llm.structured = [DENIAL, DENIAL]

    # Kendine zararın reddi başkasına zararı kapatmaz; o da sorulur.
    reply = say(client, auth_headers, third, "Hayır, düşünmüyorum.")

    others = TEXTS["others_harm"]["assessment_questions"]["mevcut_dusunce"]
    assert reply["kind"] == "safety" and others in reply["content"]
    assert states(db) == ["akut", "akut", "akut"]

    say(client, auth_headers, third, "Hayır, istemiyorum.")

    assert states(db) == ["izleme", "izleme", "izleme"]


def test_crisis_after_the_new_chat_opened_is_not_closed_by_it(client, auth_headers, fake_llm, db):
    first = crisis(client, auth_headers)
    second = new_conversation(client, auth_headers)
    say(client, auth_headers, first, SELF)
    fake_llm.structured = [DENIAL]

    say(client, auth_headers, second, "Hayır, düşünmüyorum.")

    assert states(db) == ["akut", "izleme"]


def test_login_does_not_reuse_a_light_greeting_during_a_crisis(client, auth_headers):
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "Sunumum vardı.")
    say(client, auth_headers, first, "Biraz takıldım.")
    empty = new_conversation(client, auth_headers)
    assert greeting(client, auth_headers, empty)
    say(client, auth_headers, first, SELF)

    opened = login(client, auth_headers)

    assert opened != empty
    assert opening(client, auth_headers, opened) == [("safety", APPROVED)]
    assert login(client, auth_headers) == opened  # yanıtsız soru ikinci kez açılmaz


def test_someone_elses_crisis_is_not_carried(client, auth_headers):
    from tests.conftest import register

    crisis(client, auth_headers)
    token = register(client, "baska_kisi").json()["access_token"]
    other = {"Authorization": f"Bearer {token}"}

    assert opening(client, other, new_conversation(client, other)) == []
