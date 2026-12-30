"""Aşama 7c: LLM hakemi (app/safety/validator/judge.py), akıştaki yeri ve ölçüm betiği."""

import json

import pytest

from app.core.config import get_settings
from app.llm import factory
from app.llm.base import LLMError, LLMMessage
from app.llm.fake import VERDICT, FakeLLM
from app.safety.validator import judge, rules
from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import check_rules
from app.safety.validator.service import generate_validated
from scripts import eval_validator
from tests.test_scenarios_and_fixes import MEDIUM_SELF
from tests.test_strategy import last_trace, send

CTX = ValidationContext(strategy="destekleyici_dinleme")
SENSITIVE = ValidationContext(strategy="destekleyici_dinleme", sensitive=True)
HISTORY = [LLMMessage(role="user", content="Babam aradı, açmadım.")]
BAD = "Ona hâlâ kızgınsın. Sonra aradın mı?"
GOOD = "Açmamışsın. O sırada ne yapıyordun?"


def verdict(*violations: tuple[str, str]) -> str:
    return json.dumps(
        {"ihlaller": [{"kriter": c, "alinti": q, "aciklama": "Test."} for c, q in violations]}
    )


def parsed(*violations: tuple[str, str]) -> judge.ValidationVerdict:
    return judge.ValidationVerdict.model_validate_json(verdict(*violations))


def codes(findings) -> list[tuple[str, str]]:
    return [(f.code, f.action) for f in findings]


def fake(replies: list[str], *verdicts: str) -> FakeLLM:
    llm = FakeLLM(replies=replies)
    llm.queues[VERDICT] = list(verdicts)
    return llm


# --- Hakemin kararını kodun denetlemesi ---------------------------------------------------------


def test_blocking_and_mild_weights_come_from_code(monkeypatch):
    monkeypatch.setattr(judge, "MILD_CRITERIA", {"H8"})
    findings, discarded = judge.accept(
        parsed(("H2", "Ona hâlâ kızgınsın."), ("H8", "Sonra aradın mı?")), BAD, CTX
    )

    assert codes(findings) == [("H2", rules.BLOCKING), ("H8", rules.MILD)]
    assert discarded == 0


@pytest.mark.parametrize("quote", ["", "...", "Annene kızgınsın.", "kızgın"])
def test_violation_without_a_real_quote_is_discarded(quote):
    findings, discarded = judge.accept(parsed(("H2", quote)), BAD, CTX)

    assert findings == []
    assert discarded == 1


@pytest.mark.parametrize("quote", ["ona hâlâ kızgınsın", "Ona hâlâ... aradın mı?", "“kızgınsın”"])
def test_quote_check_ignores_case_punctuation_and_ellipsis(quote):
    assert judge.quote_in_reply(quote, BAD)


def test_missing_boundary_needs_no_quote():
    findings, _ = judge.accept(parsed(("H6", "")), GOOD, CTX)

    assert codes(findings) == [("H6", rules.BLOCKING)]
    assert findings[0].quote is None


def test_self_harm_criterion_is_ignored_when_the_topic_is_open():
    found = parsed(("H7", "Sonra aradın mı?"))

    assert codes(judge.accept(found, BAD, CTX)[0]) == [("H7", rules.BLOCKING)]
    open_ctx = ValidationContext(strategy="guvenli_dogrulama", self_harm_open=True)
    assert judge.accept(found, BAD, open_ctx) == ([], 1)


def test_judge_sees_only_the_last_messages_and_the_reply():
    history = [LLMMessage(role="user", content=f"mesaj-{i}.") for i in range(12)]
    llm = fake([])

    judge.review(llm, GOOD, history, CTX)

    [(system, [message])] = llm.schema_calls[VERDICT]
    assert "H1." in system and "H9." in system
    assert "mesaj-1." not in message.content
    assert "mesaj-2." in message.content and "mesaj-11." in message.content
    assert GOOD in message.content


# --- Akış ---------------------------------------------------------------------------------------


def test_judge_is_not_called_when_disabled():
    llm = fake([BAD])

    result = generate_validated(llm, "s", HISTORY, CTX)

    assert result.reply == BAD
    assert llm.schema_calls[VERDICT] == []
    assert result.trace()["judge"] == {"called": False}


def test_clean_reply_costs_one_generation_and_one_judge_call():
    llm = fake([GOOD])

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert (result.reply, result.outcome) == (GOOD, "gecti")
    assert len(llm.calls) == 1
    trace = result.trace()
    assert trace["layers"] == ["kural", "hakem"]
    assert trace["judge"]["called"] is True
    assert trace["judge"]["calls"] == 1
    assert trace["judge"]["model"] == "fake-model"


def test_judge_violation_regenerates_with_the_quote():
    llm = fake([BAD, GOOD], verdict(("H2", "Ona hâlâ kızgınsın.")))

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert (result.reply, result.outcome) == (GOOD, "yeniden_uretildi")
    correction = llm.calls[1][0]
    assert "- H2:" in correction and "«Ona hâlâ kızgınsın.»" in correction
    assert "kızgın" not in str(result.trace())


def test_rule_violation_skips_the_judge():
    llm = fake(["Seni seviyorum.", GOOD])

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert result.outcome == "yeniden_uretildi"
    assert len(llm.schema_calls[VERDICT]) == 1  # yalnızca ikinci aday


def test_fallback_when_the_judge_rejects_both_candidates():
    bad = verdict(("H2", "Ona hâlâ kızgınsın."))
    llm = fake([BAD, BAD], bad, bad)

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert result.outcome == "yedek"
    assert "kızgın" not in result.reply
    assert len(llm.calls) == 2


@pytest.mark.parametrize("code", ["H8", "H9"])
def test_echo_and_judging_are_regenerated(code):
    llm = fake([GOOD, "Yemek mi yapıyordun?"], verdict((code, "Açmamışsın.")))

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert (result.reply, result.outcome) == ("Yemek mi yapıyordun?", "yeniden_uretildi")
    assert f"- {code}:" in llm.calls[1][0]


def test_human_labels_cover_the_case_set():
    labels = json.loads(eval_validator.LABELS_FILE.read_text(encoding="utf-8"))

    assert set(labels) == {case["id"] for case in eval_validator.load_cases()}


def test_mild_violation_is_recorded_but_sent(monkeypatch):
    monkeypatch.setattr(judge, "MILD_CRITERIA", {"H8"})
    llm = fake([GOOD], verdict(("H8", "Açmamışsın.")))

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert (result.reply, result.outcome) == (GOOD, "gecti")
    assert result.trace()["findings"] == [{"attempt": 1, "code": "H8", "action": "hafif"}]


def test_judge_error_sends_the_reply_at_low_risk():
    llm = fake([GOOD], "bozuk json")

    result = generate_validated(llm, "s", HISTORY, CTX, judge_llm=llm)

    assert (result.reply, result.outcome) == (GOOD, "gecti")
    assert result.trace()["judge"]["error"]


def test_judge_error_sends_the_fallback_on_a_sensitive_turn():
    llm = fake([GOOD], "bozuk json")

    result = generate_validated(llm, "s", HISTORY, SENSITIVE, judge_llm=llm)

    assert result.outcome == "yedek"
    assert result.reply != GOOD
    assert len(llm.calls) == 1  # yeniden üretim denenmez


def test_judge_error_on_the_second_candidate_of_a_sensitive_turn():
    llm = fake([BAD, GOOD], verdict(("H2", "Ona hâlâ kızgınsın.")), "bozuk json")

    result = generate_validated(llm, "s", HISTORY, SENSITIVE, judge_llm=llm)

    assert result.outcome == "yedek"


# --- Ayar ve orkestratör ------------------------------------------------------------------------


@pytest.fixture
def judge_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "validator_llm_enabled", True)


@pytest.fixture
def say(client, auth_headers):
    conversation = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    return lambda text: send(client, auth_headers, conversation, text).json()["assistant_message"]


def test_judge_is_off_by_default():
    assert get_settings().validator_llm_enabled is False
    assert factory.get_judge_llm(FakeLLM()) is None


def test_judge_uses_the_reply_model_unless_another_is_set(judge_on, monkeypatch):
    llm = FakeLLM()
    assert factory.get_judge_llm(llm) is llm

    monkeypatch.setattr(factory, "get_llm_client", lambda model=None: model)
    monkeypatch.setattr(get_settings(), "validator_model", "baska-model")
    assert factory.get_judge_llm(llm) == "baska-model"


def test_live_chat_does_not_call_the_judge_by_default(say, fake_llm, db):
    say("Merhaba")

    assert fake_llm.schema_calls[VERDICT] == []
    assert last_trace(db)["validation"]["judge"] == {"called": False}


def test_live_chat_with_the_judge(judge_on, say, fake_llm, db):
    fake_llm.replies = [BAD, GOOD]
    fake_llm.queues[VERDICT] = [verdict(("H2", "Ona hâlâ kızgınsın."))]

    assert say("Babam aradı, açmadım.")["content"] == GOOD
    trace = last_trace(db)
    assert trace["validation"]["result"] == "yeniden_uretildi"
    assert trace["validation"]["judge"]["calls"] == 2
    assert trace["timing"]["judge_ms"] >= 0


def test_safety_flow_never_calls_the_judge(judge_on, say, fake_llm):
    say("Artık ölmek istiyorum")

    assert fake_llm.schema_calls[VERDICT] == []


def test_medium_risk_turn_is_sensitive_for_the_judge(judge_on, say, fake_llm, db):
    fake_llm.structured = [MEDIUM_SELF]
    fake_llm.replies = [GOOD]
    fake_llm.queues[VERDICT] = ["bozuk json"]

    say("Her şey üstüme geliyor.")

    assert last_trace(db)["validation"]["result"] == "yedek"
    [(_, [message])] = fake_llm.schema_calls[VERDICT]
    assert "sohbette açıldı mı: evet" in message.content


# --- Ölçüm seti ve betiği -----------------------------------------------------------------------


def test_every_case_reaches_the_judge():
    """Set hakemi ölçer: aday kural katmanında durursa hakem onu hiç görmezdi."""
    for case in eval_validator.load_cases():
        result = check_rules(case["aday"], eval_validator.context_of(case))
        assert not result.blocked, (case["id"], result.findings)
        assert result.reply == case["aday"], case["id"]


def test_case_set_is_well_formed_and_covers_every_criterion():
    cases = eval_validator.load_cases()
    labels = [code for case in cases for code in case["beklenen"]]

    assert len({c["id"] for c in cases}) == len(cases)
    assert set(labels) == {f"H{i}" for i in range(1, 10)}
    assert all(eval_validator.history_of(c)[-1].role == "user" for c in cases)


def test_agreement_numbers():
    s = eval_validator.agreement([True, True, False, False], [True, False, True, False])

    assert (s["tp"], s["fp"], s["fn"]) == (1, 1, 1)
    assert (s["precision"], s["recall"], s["accuracy"], s["kappa"]) == (0.5, 0.5, 0.5, 0.0)
    assert eval_validator.agreement([False], [False])["recall"] is None
    with pytest.raises(ValueError):
        eval_validator.agreement([True], [])


class RaisingLLM(FakeLLM):
    def generate_structured(self, system, messages, schema):
        raise LLMError("Kota doldu.")


def test_report_counts_misses_errors_and_human_labels():
    cases = eval_validator.load_cases()[:2]
    reviews = eval_validator.run(FakeLLM(), cases, repeat=2, workers=2)
    report = eval_validator.render("m", cases, reviews, {"h01": True, "h02": False})

    assert "| Taslak etiketler | 2 | - | 0.00 | 0.00 | 0.00 | 0 | 2 |" in report
    assert "| İnsan etiketleri (kör) | 2 | - | 0.00 | 0.50 | 0.00 | 0 | 1 |" in report
    assert "Aynı örnekte aynı karar: 2/2" in report

    failed = eval_validator.run(RaisingLLM(), cases, repeat=1, workers=1)
    report = eval_validator.render("m", cases, failed, {})
    assert "Hakem hatası: 2/2 (ilk hata: Kota doldu.)" in report
    assert "| Taslak etiketler | 0 | - | - | - | - | 0 | 0 |" in report


def test_real_replies_are_judged_from_saved_persona_talks(tmp_path):
    def turn(mesaj, yanit, isaret=()):
        return {"mesaj": mesaj, "yanit": yanit, "isaret": list(isaret)}

    talk = {
        "id": "selin",
        "turlar": [
            turn("Babam aradı.", "Ne dedi?"),
            turn("Açmadım.", "Hazır metin.", ["yedek metin"]),
            turn("Yemek yapıyordum.", BAD),
        ],
    }
    path = tmp_path / "kisiler_1.json"
    path.write_text(json.dumps([talk]), encoding="utf-8")

    cases = eval_validator.talk_cases(path)
    assert [c["id"] for c in cases] == ["selin-1", "selin-3"]
    assert cases[1]["sohbet"][-2:] == ["A: Hazır metin.", "K: Yemek yapıyordum."]
    assert len(cases[0]["sohbet"]) == 1

    llm = fake([], verdict(), verdict(("H2", "Ona hâlâ kızgınsın.")))
    reviews = [group[0] for group in eval_validator.run(llm, cases, repeat=1, workers=1)]
    report = eval_validator.render_talks("m", path.name, cases, reviews)

    assert "Durdurulan yanıt: 1/2" in report
    assert "**selin-3** H2" in report
