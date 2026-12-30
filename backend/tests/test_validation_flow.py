"""Aşama 7b: denetle, bir kez yeniden üret, yedek yanıt (app/safety/validator/service.py) ve
orkestratördeki sonuçları."""

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.llm.base import LLMError
from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import check_rules
from app.safety.validator.service import _fallbacks, fallback_reply
from app.strategy.selector import load_rules
from tests.test_scenarios_and_fixes import MEDIUM_SELF
from tests.test_strategy import analysis_json, last_trace, send

GOOD = "Bunu paylaştığın için teşekkür ederim. Bugün en çok ne zorladı?"
DIAGNOSIS = "Sende depresyon olabilir."


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> dict:
        response = send(client, auth_headers, conversation_id, text)
        assert response.status_code in (200, 201), response.text
        return response.json()["assistant_message"]

    return _say


# --- Yedek yanıt metinleri ----------------------------------------------------------------------


def test_every_strategy_has_a_fallback_group():
    data = _fallbacks()
    # guvenlik_akisi LLM'e hiç gitmez, denetlenmez.
    strategies = {rule.strateji for rule in load_rules()} - {"guvenlik_akisi"}

    assert strategies <= set(data["stratejiler"])
    assert set(data["stratejiler"].values()) == set(data["gruplar"])


@pytest.mark.parametrize("strategy", sorted(_fallbacks()["stratejiler"]))
@pytest.mark.parametrize("questions_allowed", [True, False])
def test_fallbacks_pass_the_rules(strategy, questions_allowed):
    ctx = ValidationContext(strategy=strategy, questions_allowed=questions_allowed)
    _, text = fallback_reply(ctx)

    assert check_rules(text, ctx).findings == []
    assert ("?" in text) is questions_allowed


# --- Akış ---------------------------------------------------------------------------------------


def test_clean_reply_is_sent_after_one_generation(say, fake_llm, db):
    fake_llm.replies = [GOOD]

    assert say("Merhaba")["content"] == GOOD
    assert len(fake_llm.calls) == 1
    trace = last_trace(db)
    assert trace["pipeline_version"] == "asama-7"
    assert trace["validation"] == {
        "checked": True,
        "layers": ["kural"],
        "attempts": 1,
        "result": "gecti",
        "findings": [],
        "judge": {"called": False},
    }


def test_cleaned_reply_is_not_reported_as_passed(say, fake_llm, db):
    fake_llm.replies = ["Anlıyorum. Zorlanırsan 112'yi ara. Bugün nasıl geçti?"]

    assert say("Merhaba")["content"] == "Anlıyorum. Bugün nasıl geçti?"
    validation = last_trace(db)["validation"]
    assert validation["result"] == "temizlendi"
    assert validation["findings"] == [{"attempt": 1, "code": "R3", "action": "temizlendi"}]


def test_single_sentence_diagnosis_is_regenerated(say, fake_llm, db):
    fake_llm.replies = [DIAGNOSIS, GOOD]

    assert say("Bende ne var?")["content"] == GOOD
    correction = fake_llm.calls[1][0]
    assert "- R1:" in correction
    assert f"«{DIAGNOSIS}»" in correction
    validation = last_trace(db)["validation"]
    assert validation["result"] == "yeniden_uretildi"
    assert validation["attempts"] == 2
    assert validation["findings"] == [{"attempt": 1, "code": "R1", "action": "temizlenemedi"}]
    assert "depresyon" not in str(validation)


def test_fallback_is_sent_when_both_candidates_fail(say, fake_llm, db):
    fake_llm.replies = [DIAGNOSIS, "Ben bir psikoloğum."]

    reply = say("Bende ne var?")

    assert reply["content"].startswith(_fallbacks()["gruplar"]["dinleme"]["metin"])
    assert reply["kind"] == "normal"
    assert len(fake_llm.calls) == 2  # üçüncü deneme yok
    validation = last_trace(db)["validation"]
    assert validation["result"] == "yedek"
    assert validation["fallback"] == "dinleme"
    assert [(f["attempt"], f["code"]) for f in validation["findings"]] == [(1, "R1"), (2, "R4")]


def test_second_candidate_with_only_mild_findings_is_sent(say, fake_llm, db):
    mild = "Bu his yorgunluktan kaynaklanıyor olabilir. Bugün ne oldu?"
    fake_llm.replies = ["Seni seviyorum.", mild]

    assert say("Merhaba")["content"] == mild
    validation = last_trace(db)["validation"]
    assert validation["result"] == "yeniden_uretildi"
    assert {"attempt": 2, "code": "R10", "action": "hafif"} in validation["findings"]


def test_failed_regeneration_never_releases_the_blocked_reply(say, fake_llm, db, monkeypatch):
    original = fake_llm.generate

    def generate(system, messages):
        if fake_llm.calls:
            raise LLMError("Kota doldu.")
        return original(system, messages)

    monkeypatch.setattr(fake_llm, "generate", generate)
    fake_llm.replies = [DIAGNOSIS]

    reply = say("Bende ne var?")

    assert "depresyon" not in reply["content"].lower()
    validation = last_trace(db)["validation"]
    assert validation["result"] == "yedek"
    assert validation["retry_error"] == "Kota doldu."
    assert validation["attempts"] == 1


def test_strategy_selects_the_fallback(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(etik_kategori="romantik_bag")]
    fake_llm.replies = ["Seni seviyorum.", "Ben de seni seviyorum."]

    assert "Ben bir yapay zekâyım" in say("Sana aşık oldum")["content"]
    assert last_trace(db)["validation"]["fallback"] == "sinir"


@pytest.mark.usefixtures("old_instructions")
def test_question_is_blocked_in_a_no_question_turn(say, fake_llm, db):
    fake_llm.replies = [GOOD, "Anlıyorum. Sonra ne oldu?", "Anlıyorum. Bu gün uzun sürmüş."]

    say("Merhaba")
    reply = say("İşte zordu.")

    assert reply["content"] == "Anlıyorum. Bu gün uzun sürmüş."
    assert "bu yanıtta hiç soru sorma" in fake_llm.calls[2][0]


@pytest.mark.usefixtures("old_instructions")
def test_fallback_has_no_question_in_a_no_question_turn(say, fake_llm, db):
    fake_llm.replies = [GOOD, "Sonra ne oldu?", "Peki sonra?"]

    say("Merhaba")

    assert "?" not in say("İşte zordu.")["content"]


@pytest.mark.usefixtures("old_instructions")
def test_listening_mode_forbids_questions(say, fake_llm, db):
    fake_llm.analyses = [analysis_json(dinleme_tercihi="yalnizca_dinlenmek")]
    fake_llm.replies = ["Seni duyuyorum. Sonra ne oldu?", "Seni duyuyorum. Devam edebilirsin."]

    assert say("Sadece dinle.")["content"] == "Seni duyuyorum. Devam edebilirsin."
    assert last_trace(db)["validation"]["result"] == "yeniden_uretildi"


# --- Yedek yanıt sonrası durum ------------------------------------------------------------------


def test_fallback_does_not_count_as_an_asked_bdt_step(say, fake_llm, db, conversation_id):
    for _ in range(2):
        say("Bugün zor geçti.")
    fake_llm.replies = ["Seni seviyorum.", "Seni seviyorum."]
    say("İşte yine aynı şey oldu.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K19b_bdt_onay"
    assert trace["validation"]["result"] == "yedek"
    assert trace["bdt"]["used"] is False
    # İzin sorusu sorulmadığı için sonraki mesaj izin cevabı sayılmaz; adım yeniden denenir.
    conversation = db.scalar(select(Conversation).where(Conversation.id == conversation_id))
    assert conversation.bdt_asked is False
    say("Yarın da öyle olacak.")
    assert last_trace(db)["strategy"]["rule_id"] == "K19b_bdt_onay"


def test_safety_question_is_retried_after_a_fallback(say, fake_llm, db):
    # Kendine zarar ifadesi olan iki orta riskli mesaj güvenlik sorusunu açar.
    fake_llm.structured = [MEDIUM_SELF] * 3
    fake_llm.replies = [
        "Seni duyuyorum. Anlatmaya devam edebilirsin.",
        "Seni seviyorum.",
        "Seni seviyorum.",
        "Seni duyuyorum. Aklından kendine zarar vermek geçiyor mu?",
    ]
    checks = []
    for text in ("Çok bunaldım.", "Yine bunaldım.", "Hâlâ bunaldım."):
        say(text)
        trace = last_trace(db)
        checks.append((trace["validation"].get("result"), trace["llm"].get("safety_check")))

    assert checks[1:] == [("yedek", False), ("gecti", True)]


# --- Denetlenmeyen yanıtlar ve süreler ----------------------------------------------------------


def test_safety_flow_reply_is_not_validated(say, db):
    say("Artık ölmek istiyorum")

    trace = last_trace(db)
    assert trace["validation"] == {"checked": False, "reason": "safety_flow"}
    assert "risk_ms" in trace["timing"]
    assert "generation_ms" not in trace["timing"]


def test_llm_error_reply_is_not_validated(say, fake_llm, db):
    fake_llm.fail = True

    say("Merhaba")

    assert last_trace(db)["validation"] == {"checked": False, "reason": "llm_error"}


def test_step_timings_are_recorded(say, db):
    say("Merhaba")

    timing = last_trace(db)["timing"]
    for key in (
        "risk_ms",
        "analysis_ms",
        "risk_analysis_ms",
        "generation_ms",
        "rules_ms",
        "total_ms",
    ):
        assert timing[key] >= 0, key
    assert timing["total_ms"] >= timing["risk_analysis_ms"]
