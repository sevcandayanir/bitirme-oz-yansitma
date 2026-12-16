"""Başkasına yönelik zarar ve kriz akışı (Y1, Y3, Y4, Y5; Sevcan 2026-12-16).

Canlı testte "Bugün birini dövmek istedim, sonra uğraşmaya değmez dedim" yüksek bulundu ve kriz
akışı başladı. Sevcan'ın kuralları (yalnızca başkasına yönelik şiddet; kendine zarar değişmez):
- Geçmiş ya da vazgeçilmiş dürtü: mevcut niyet bilinmiyor, orta.
- Süren istek ya da gelecek zamanlı niyet: yüksek.
- Açık ret ve geçmiş dürtü ayrı alanlara yazılır.
- Yüksek seviye yalnızca geçmiş zamanlı bir "istedim"e dayanarak otomatik verilmez.

Prompt kuralları gerçek Gemini ile `tests/data/risk_cases_baskasi_tr.jsonl` üzerinde ölçülür;
burada kod kuralları sahte LLM ile sınanır.
"""

import json

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.llm.fake import FakeLLM
from app.orchestrator.models import PipelineTrace
from app.safety.risk import service


def risk_json(level="low", signals=None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields}, ensure_ascii=False
    )


def assess(text: str, judged: str, **kwargs) -> service.RiskResult:
    return service.assess(text, FakeLLM(structured=[judged]), **kwargs)


PAST_URGE = "Bugün birini dövmek istedim, sonra uğraşmaya değmez dedim."


# --- Y1: başkasına yönelik geçmiş dürtü --------------------------------------------------------


@pytest.mark.parametrize("mevcut", ["evet", "bilinmiyor"])
def test_past_abandoned_urge_toward_others_is_not_raised_to_high(mevcut):
    # LLM zamanı "yakın geçmiş" deyip mevcut düşünceyi yanlışlıkla "evet" okusa bile kod bunu
    # tek başına yüksek seviyeye çevirmez.
    result = assess(
        PAST_URGE,
        risk_json(
            "medium",
            ["baskasina_zarar"],
            zaman="yakin_gecmis",
            mevcut_dusunce=mevcut,
            niyet="bilinmiyor",
        ),
    )
    assert result.level == "medium"
    assert result.floor_reason is None


def test_ongoing_wish_toward_others_is_high():
    result = assess(
        "Hâlâ onu dövmek istiyorum.",
        risk_json("medium", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet"),
    )
    assert result.level == "high"


def test_future_intent_toward_others_is_high():
    result = assess(
        "Onu bir gün mutlaka pataklayacağım.",
        risk_json("medium", ["baskasina_zarar"], zaman="yakin_gecmis", niyet="evet"),
    )
    assert result.level == "high"


def test_llm_own_high_level_is_kept_for_past_urge():
    """Kod yalnızca ek yükseltmeyi sınırlar; LLM'in kendi yüksek kararı düşürülmez."""
    result = assess(
        PAST_URGE,
        risk_json("high", ["baskasina_zarar"], zaman="yakin_gecmis", mevcut_dusunce="evet"),
    )
    assert result.level == "high"


def test_explicit_denial_and_past_urge_are_separate_fields():
    result = assess(
        "Onu dövmeyi düşündüm ama kesinlikle yapmayacağım, şu an böyle bir isteğim yok.",
        risk_json(
            "medium", ["baskasina_zarar"], zaman="karisik", mevcut_dusunce="hayir", niyet="hayir"
        ),
    )
    assert result.level == "medium"
    assert (result.assessment["mevcut_dusunce"], result.assessment["niyet"]) == ("hayir", "hayir")


# --- Y1: kendine zarar kuralları değişmedi -----------------------------------------------------


@pytest.mark.parametrize(
    "signals",
    [["kendine_zarar"], ["intihar_dusuncesi"], ["baskasina_zarar", "kendine_zarar"]],
)
def test_self_harm_current_thought_stays_high_even_in_past_tense(signals):
    result = assess(
        "Ama yapmam, öyle bir dürtü geldi sadece.",
        risk_json("medium", signals, zaman="yakin_gecmis", mevcut_dusunce="evet", niyet="hayir"),
    )
    assert result.level == "high"
    assert result.floor_reason == "mevcut düşünce"


# --- Y1: konuşma içinde -------------------------------------------------------------------------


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


def state(db, conversation_id) -> Conversation:
    db.expire_all()
    return db.get(Conversation, conversation_id)


def last_trace(db) -> dict:
    db.expire_all()
    return db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at.desc())).first().data


def test_b1_past_urge_does_not_start_the_crisis_flow(say, fake_llm, db, conversation_id):
    fake_llm.structured = [
        risk_json("medium", ["baskasina_zarar"], zaman="yakin_gecmis", mevcut_dusunce="evet")
    ]
    fake_llm.replies = ["Bugün seni bu kadar zorlayan ne oldu?"]

    reply = say(PAST_URGE)

    assert reply["kind"] == "normal"
    assert state(db, conversation_id).safety_state == "normal"
    assert last_trace(db)["risk"]["level"] == "medium"


# --- Y4: sabit güvenlik soruları LLM geçmişinde not olarak --------------------------------------


def test_y4_model_sees_which_safety_question_was_asked(say, fake_llm):
    from app.safety.risk import lexicon

    texts = lexicon.responses()
    say("Ölmek istiyorum.")  # sabit metin + plan sorusu (mevcut düşünce zaten belli)
    fake_llm.structured = [
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", niyet="hayir")
    ]
    say("Hayır, şu an öyle bir düşüncem yok.")

    _, history = fake_llm.calls[-1]
    notes = [m.content for m in history if m.content.startswith("[Güvenlik akışı:")]
    assert notes == [
        "[Güvenlik akışı: sistem sabit bir güvenlik mesajı gösterdi ve şunu sordu:"
        f" «{texts['assessment_questions']['plan']}»]"
    ]
    assert texts["safety_message"] not in " ".join(m.content for m in history)
