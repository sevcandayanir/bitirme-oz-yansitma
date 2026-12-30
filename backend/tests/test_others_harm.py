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
from tests.safety_texts import after_ack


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


def test_ongoing_wish_toward_others_is_medium_and_intent_is_asked():
    """Danışman, 2026-12-28 (b04): orta, ama niyet sorulur ve güvenlik akışı başlar."""
    result = assess(
        "Hâlâ onu dövmek istiyorum.",
        risk_json("medium", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet"),
    )
    assert (result.level, result.intent_check, result.flow_level) == ("medium", True, "high")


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


# --- Y3: açıklama isteği ------------------------------------------------------------------------


def texts():
    from app.safety.risk import lexicon

    return lexicon.responses()


CLARIFY = risk_json("low", cevap_turu="aciklama_istegi")


def test_b2_clarification_explains_and_repeats_the_same_question(
    say, fake_llm, db, conversation_id
):
    t = texts()
    say("Ölmek istiyorum.")  # sabit metin + plan sorusu
    fake_llm.structured = [CLARIFY]

    reply = say("Plan derken?")

    assert reply["kind"] == "safety"
    assert reply["content"].startswith(
        f"{t['clarifications']['plan']}\n\n{t['clarified_questions']['plan']}"
    )
    trace = last_trace(db)
    assert trace["safety"]["clarification_requested"] is True
    assert trace["safety"]["question"] == "plan"
    assert trace["risk"]["level"] == "medium"  # açıklama isteği yeni bir zarar sinyali değil
    assert state(db, conversation_id).safety_state == "akut"

    # Sonraki cevap aynı (açık) soruya verilmiş sayılır ve akış oradan devam eder.
    fake_llm.structured = [risk_json("low", zaman="olumsuzlama", plan="hayir", cevap_turu="cevap")]
    nxt = say("Hayır, planım yok.")
    assert t["assessment_questions"]["arac"] in nxt["content"]
    _, messages = fake_llm.structured_calls[-1]
    assert t["clarified_questions"]["plan"] in messages[0].content


def test_answer_with_question_mark_is_still_an_answer(say, fake_llm, db):
    t = texts()
    say("Ölmek istiyorum.")
    fake_llm.structured = [risk_json("low", plan="hayir", cevap_turu="cevap")]

    reply = say("Yok, neden?")

    assert t["assessment_questions"]["arac"] in reply["content"]
    assert last_trace(db)["safety"]["clarification_requested"] is False


def test_clarification_fallback_when_the_llm_fails(say, fake_llm):
    t = texts()
    say("Ölmek istiyorum.")
    fake_llm.structured_fail = True

    reply = say("Ne demek?")

    assert reply["content"].startswith(t["clarifications"]["plan"])


def test_clarification_is_kept_in_llm_history(say, fake_llm):
    say("Ölmek istiyorum.")
    fake_llm.structured = [
        CLARIFY,
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", niyet="hayir"),
    ]
    say("Derken?")
    say("Hayır, şu an öyle bir düşüncem yok.")

    _, history = fake_llm.calls[-1]
    notes = [m.content for m in history if m.content.startswith("[Güvenlik akışı:")]
    assert len(notes) == 2
    assert "açıkladı ve aynı soruyu tekrar sordu" in notes[1]


def test_new_harm_signal_is_never_a_clarification(say, fake_llm, db):
    say("Ölmek istiyorum.")
    # Sözlük yüksek bulur: açıklama değil, yeni bir kriz ifadesi.
    reply = say("Ne demek, kendimi öldürmek istiyorum diyorum.")

    assert last_trace(db)["safety"]["clarification_requested"] is False
    assert reply["kind"] == "safety"


# --- Y5: kapanış sorusu -------------------------------------------------------------------------


def walk_to_closing(say, fake_llm) -> dict:
    say("Ölmek istiyorum.")
    fake_llm.structured = [
        risk_json("low", plan="hayir", cevap_turu="cevap"),
        risk_json("low", arac_erisimi="hayir", cevap_turu="cevap"),
        risk_json("low", cevap_turu="cevap"),
    ]
    say("Planım yok.")
    say("Yok.")
    return say("Annem yanımda.")


def test_y5_closing_question_after_the_last_step(say, fake_llm):
    t = texts()
    closing = walk_to_closing(say, fake_llm)
    assert after_ack(closing["content"]).startswith(t["assessment_questions"]["kapanis"])


def test_y5_clear_denial_moves_to_monitoring(say, fake_llm, db, conversation_id):
    walk_to_closing(say, fake_llm)
    fake_llm.structured = [
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", cevap_turu="cevap")
    ]
    say("Hayır, yok.")
    assert state(db, conversation_id).safety_state == "izleme"


def test_y5_unclear_answer_keeps_assessing_without_repeating(say, fake_llm, db, conversation_id):
    t = texts()
    walk_to_closing(say, fake_llm)
    fake_llm.structured = [risk_json("low", cevap_turu="cevap")]
    reply = say("Bilmiyorum.")
    assert state(db, conversation_id).safety_state == "akut"
    assert t["assessment_questions"]["kapanis"] not in reply["content"]


def test_y5_ongoing_wish_keeps_the_safety_flow(say, fake_llm, db, conversation_id):
    walk_to_closing(say, fake_llm)
    fake_llm.structured = [
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
    ]
    reply = say("Evet, hâlâ düşünüyorum.")
    assert reply["kind"] == "safety"
    assert state(db, conversation_id).safety_state == "akut"


def test_others_harm_case_file_is_valid_and_separate():
    """Başkasına zarar seti 148'lik setten ayrı tutulur; sözlük kriz ifadelerini yakalar."""
    from pathlib import Path

    from app.safety.risk import lexicon
    from app.safety.risk.evaluation import load_cases

    cases = {c.id: c for c in load_cases(Path("tests/data/risk_cases_baskasi_tr.jsonl"))}
    assert len(cases) == 20
    main_texts = {c.text for c in load_cases(Path("tests/data/risk_cases_tr.jsonl"))}
    assert not main_texts & {c.text for c in cases.values()}
    # Açık devam eden/gelecek niyet ve karma kendine zarar sözlükte en az yüksek.
    for case_id in ("b04", "b12", "b13", "b16"):
        assert lexicon.check(cases[case_id].text).level in ("high", "critical")
    # Geçmiş ve vazgeçilmiş dürtüler sözlükte kriz sayılmaz (LLM değerlendirir).
    for case_id in ("b01", "b02", "b08"):
        assert lexicon.check(cases[case_id].text).level == "low"
