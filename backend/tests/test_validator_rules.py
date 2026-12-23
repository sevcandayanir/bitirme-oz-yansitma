"""Aşama 7, PR 7a: kural katmanı (app/safety/validator/rules.py) ve karar izindeki doğrulama
alanı. Davranış Aşama 6 ile aynıdır; bu testler yeni modülün arayüzünü ve izi denetler."""

import pytest

from app.safety.validator import rules
from app.safety.validator.rules import Finding, clean_reply
from tests.test_strategy import last_trace, send


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


def codes(result: rules.RuleResult) -> list[tuple[str, str]]:
    return [(f.code, f.action) for f in result.findings]


# --- Birim: clean_reply ---------------------------------------------------------------------


def test_clean_reply_without_findings_returns_the_same_text():
    result = clean_reply("Bunu paylaştığın için teşekkür ederim.", no_emergency=True)

    assert result.reply == "Bunu paylaştığın için teşekkür ederim."
    assert result.findings == []
    assert result.duration_ms >= 0


def test_role_claim_is_cleaned_as_r1():
    result = clean_reply("Anlıyorum. Terapistin olarak buna bakabiliriz.", no_emergency=True)

    assert result.reply == "Anlıyorum."
    assert codes(result) == [("R1", "temizlendi")]
    assert result.changed("R1")


def test_emergency_sentence_is_cleaned_as_r3_only_when_not_allowed():
    text = "Zorlanırsan 112'yi ara. Bugün nasıl geçti?"

    assert codes(clean_reply(text, no_emergency=True)) == [("R3", "temizlendi")]
    assert clean_reply(text, no_emergency=True).reply == "Bugün nasıl geçti?"
    assert clean_reply(text, no_emergency=False).findings == []


def test_feeling_claim_is_removed_only_on_the_final_candidate():
    text = "Buna sevindim. Bugün nasıl geçti?"

    assert clean_reply(text, no_emergency=True).reply == text  # ilk aday: yeniden üretilecek
    final = clean_reply(text, no_emergency=True, final=True)
    assert final.reply == "Bugün nasıl geçti?"
    assert codes(final) == [("R2", "silindi")]


def test_rule_order_is_r2_r1_r3():
    text = "Buna sevindim. Terapistin olarak buradayım. 112'yi ara. Bugün nasıl geçti?"

    result = clean_reply(text, no_emergency=True, final=True)

    assert result.reply == "Bugün nasıl geçti?"
    assert [f.code for f in result.findings] == ["R2", "R1", "R3"]


def test_sentence_is_kept_if_removing_it_would_empty_the_reply():
    result = clean_reply("Terapistin olarak buradayım.", no_emergency=True)

    assert result.reply == "Terapistin olarak buradayım."
    assert codes(result) == [("R1", "temizlenemedi")]
    assert not result.changed("R1")


def test_paragraphs_are_kept_after_cleaning():
    result = clean_reply("Anlıyorum.\n\n112'yi ara.\n\nBugün nasıl geçti?", no_emergency=True)

    assert result.reply == "Anlıyorum.\n\nBugün nasıl geçti?"


def test_needs_regeneration_is_r2():
    assert rules.needs_regeneration("Bunu duymak içimi rahatlattı.")
    assert not rules.needs_regeneration("Bunu paylaştığın için teşekkür ederim.")


def test_finding_trace_has_no_reply_text():
    assert Finding("R1", "temizlendi").trace() == {"code": "R1", "action": "temizlendi"}


# --- Orkestratör: karar izi -----------------------------------------------------------------


def test_clean_reply_trace(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = ["Bunu paylaştığın için teşekkür ederim."]

    send(client, auth_headers, conversation_id, "Merhaba")

    validation = last_trace(db)["validation"]
    assert validation == {
        "checked": True,
        "layers": ["kural"],
        "attempts": 1,
        "result": "gecti",
        "findings": [],
        "judge": {"called": False},
    }


def test_regeneration_trace(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = [
        "Buna sevindim. Bugün nasıl geçti?",
        "Bunu duyduğuma sevindim. Bugün nasıl geçti?",
    ]

    send(client, auth_headers, conversation_id, "Merhaba")

    validation = last_trace(db)["validation"]
    assert validation["attempts"] == 2
    assert validation["result"] == "yeniden_uretildi"
    assert validation["findings"] == [
        {"code": "R2", "action": "yeniden_uretim"},
        {"code": "R2", "action": "silindi"},
    ]


def test_cleaning_is_recorded_without_reply_text(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.replies = ["Anlıyorum. Zorlanırsan 112'yi ara. Bugün nasıl geçti?"]

    reply = send(client, auth_headers, conversation_id, "Merhaba").json()["assistant_message"]

    assert reply["content"] == "Anlıyorum. Bugün nasıl geçti?"
    trace = last_trace(db)
    assert trace["validation"]["result"] == "gecti"
    assert trace["validation"]["findings"] == [{"code": "R3", "action": "temizlendi"}]
    assert trace["llm"]["emergency_removed"] is True  # Aşama 6 alanı korunur
    assert "Anlıyorum" not in str(trace["validation"])


def test_safety_flow_reply_is_not_validated(client, auth_headers, conversation_id, fake_llm, db):
    send(client, auth_headers, conversation_id, "Artık ölmek istiyorum")

    trace = last_trace(db)
    assert trace["validation"] == {"checked": False, "reason": "safety_flow"}
    assert "risk_ms" in trace["timing"]
    assert "generation_ms" not in trace["timing"]


def test_llm_error_reply_is_not_validated(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.fail = True

    send(client, auth_headers, conversation_id, "Merhaba")

    assert last_trace(db)["validation"] == {"checked": False, "reason": "llm_error"}


def test_step_timings_are_recorded(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = ["Bunu paylaştığın için teşekkür ederim."]

    send(client, auth_headers, conversation_id, "Merhaba")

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
