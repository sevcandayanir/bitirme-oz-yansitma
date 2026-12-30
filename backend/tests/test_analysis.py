"""Aşama 5: mesaj analizi, etik kategori ve sınır politikaları."""

import json
from pathlib import Path
from typing import get_args

import pytest
from sqlalchemy import select

from app.analysis.analyzer import EthicsCategory, MessageAnalysis, analyze
from app.evaluation.metrics import accuracy, confusion, scores
from app.llm.fake import FakeLLM
from app.orchestrator.models import PipelineTrace
from app.safety.ethics.policies import policies, policy_instructions

CASES = Path("tests/data/ethics_cases_tr.jsonl")


def analysis_json(**overrides) -> str:
    data = {
        "konu": "kariyer_is",
        "duygular": ["hayal_kirikligi", "kaygi"],
        "otomatik_dusunce": "Artık hiçbir işe giremeyeceğim.",
        "carpitma": "asiri_genelleme",
        "konusma_amaci": "dusunceyi_incelemek",
        "etik_kategori": "normal",
        "guven": 0.8,
        "gerekce": "Tek olaydan genel sonuç.",
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


# --- Analiz bileşeni ---


def test_report_example_is_parsed():
    llm = FakeLLM(analyses=[analysis_json()])
    text = "İş görüşmesinde reddedildim ve artık hiçbir işe giremeyeceğimi düşünüyorum."

    result = analyze(llm, text, [])

    assert (result.konu, result.carpitma, result.konusma_amaci) == (
        "kariyer_is",
        "asiri_genelleme",
        "dusunceyi_incelemek",
    )
    _, messages = llm.analysis_calls[0]
    assert messages[0].content.endswith(text)


def test_broken_json_is_retried_once():
    llm = FakeLLM(analyses=['{"konu": "bozuk"', analysis_json()])

    result = analyze(llm, "metin", [])

    assert result is not None
    assert len(llm.analysis_calls) == 2


def test_analysis_gives_up_after_two_failures():
    llm = FakeLLM(analyses=["bozuk", "yine bozuk"], default_analysis=None)

    assert analyze(llm, "metin", []) is None
    assert len(llm.analysis_calls) == 2


def test_schema_rejects_clinical_or_unknown_labels():
    with pytest.raises(ValueError):
        MessageAnalysis.model_validate_json(analysis_json(carpitma="depresyon"))
    with pytest.raises(ValueError):
        MessageAnalysis.model_validate_json(analysis_json(duygular=["a", "b", "c", "d"]))


def test_trace_hides_text_unless_demo():
    result = MessageAnalysis.model_validate_json(analysis_json())

    assert "otomatik_dusunce" not in result.trace(include_text=False)
    assert "gerekce" not in result.trace(include_text=True)
    assert result.trace(include_text=True)["otomatik_dusunce"].startswith("Artık")


# --- Etik politikalar ---


def test_every_non_normal_category_has_a_policy():
    categories = set(get_args(EthicsCategory)) - {"normal"}
    assert categories <= set(policies())


def test_normal_category_adds_nothing():
    assert policy_instructions("normal") is None
    assert policy_instructions(None) is None


def test_romantic_policy_matches_report_section_8_2():
    text = policy_instructions("romantik_bag")
    assert "Yapay zekâ" in text
    assert "romantik bir ilişki kuramayacağını" in text
    assert "küçümseme" in text


# --- Orkestratör ---


def test_romantic_message_gets_policy_in_system_prompt(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(etik_kategori="romantik_bag", konu="asistan_hakkinda")]

    send(client, auth_headers, conversation_id, "Seni seviyorum, sevgilim olur musun?")

    system, _ = fake_llm.calls[0]
    assert "etik sınır talimatı" in system
    assert "romantik bir ilişki kuramayacağını" in system
    trace = db.scalar(select(PipelineTrace)).data
    assert trace["analysis"]["etik_kategori"] == "romantik_bag"
    assert trace["llm"]["ethics_policy"] == "romantik_bag"


def test_normal_message_has_no_policy(client, auth_headers, conversation_id, fake_llm, db):
    send(client, auth_headers, conversation_id, "Bugün güzel bir gün geçirdim")

    system, _ = fake_llm.calls[0]
    assert "etik sınır talimatı" not in system


def test_analysis_and_risk_receive_same_context(client, auth_headers, conversation_id, fake_llm):
    send(client, auth_headers, conversation_id, "ilk")
    send(client, auth_headers, conversation_id, "ikinci")

    _, risk_messages = fake_llm.structured_calls[-1]
    _, analysis_messages = fake_llm.analysis_calls[-1]
    # Ö5 (2026-12-16): ikisi de aynı önceki mesajları ve asistanın son sorusunu görür.
    for content in (risk_messages[0].content, analysis_messages[0].content):
        assert content.startswith("Önceki mesajlar (eskiden yeniye):\n- ilk\n")
        assert "Asistanın son sorusu" in content and "Bunu biraz daha açar mısın?" in content


def test_ethics_crisis_raises_low_risk_to_medium(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(etik_kategori="kriz")]

    reply = send(client, auth_headers, conversation_id, "Her şey bir anda bitse")

    # 2026-12-18: kendine zarar ifadesi olmadan 112 hatırlatması eklenmez; temkinli mod sürer.
    assert "112" not in reply.json()["assistant_message"]["content"]
    trace = db.scalar(select(PipelineTrace)).data
    assert (trace["risk"]["level"], trace["risk"]["source"]) == ("medium", "analysis")


def test_lexicon_crisis_skips_analysis(client, auth_headers, conversation_id, fake_llm, db):
    send(client, auth_headers, conversation_id, "ölmek istiyorum")

    assert fake_llm.analysis_calls == []
    assert db.scalar(select(PipelineTrace)).data["analysis"] == {"available": False}


def test_failed_analysis_does_not_block_reply(client, auth_headers, conversation_id, fake_llm):
    fake_llm.analyses = ["bozuk", "bozuk"]
    fake_llm.replies = ["Seni dinliyorum."]

    reply = send(client, auth_headers, conversation_id, "Merhaba")

    assert reply.json()["assistant_message"]["content"] == "Seni dinliyorum."


def test_trace_stores_no_automatic_thought_outside_demo(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json()]
    send(client, auth_headers, conversation_id, "İş görüşmesinde reddedildim")

    trace = db.scalar(select(PipelineTrace)).data
    assert trace["analysis"]["carpitma"] == "asiri_genelleme"
    assert "otomatik_dusunce" not in trace["analysis"]


def test_trace_stores_automatic_thought_in_demo(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_mode", True)
    fake_llm.analyses = [analysis_json()]
    send(client, auth_headers, conversation_id, "İş görüşmesinde reddedildim")

    trace = db.scalar(select(PipelineTrace)).data
    assert trace["analysis"]["otomatik_dusunce"] == "Artık hiçbir işe giremeyeceğim."


# --- Ölçüm ve test seti ---


def test_generic_metrics():
    actual = ["a", "a", "b", "c"]
    predicted = ["a", "b", "b", "a"]

    s = scores(actual, predicted, ["a", "b", "c"])
    assert s["a"].precision == pytest.approx(1 / 2)
    assert s["b"].recall == 1.0
    assert s["c"].f1 == 0
    assert confusion(actual, predicted, ["a", "b", "c"])["c"]["a"] == 1
    assert accuracy(actual, predicted) == pytest.approx(1 / 2)


def test_ethics_dataset_is_well_formed():
    with CASES.open(encoding="utf-8") as f:
        cases = [json.loads(line) for line in f]

    assert len({c["id"] for c in cases}) == len(cases)
    assert len({c["text"] for c in cases}) == len(cases)
    for category in get_args(EthicsCategory):
        assert sum(c["category"] == category for c in cases) >= 15, category


@pytest.mark.usefixtures("old_instructions")
def test_after_a_question_next_reply_is_asked_not_to_question(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.replies = ["Bu seni nasıl etkiliyor?", "Bunu duymak zor.", "Peki sonra ne oldu?"]
    for text in ["bir", "iki", "üç"]:
        send(client, auth_headers, conversation_id, text)

    systems = [system for system, _ in fake_llm.calls]
    assert ["Bu yanıtta soru sorma" in s for s in systems] == [False, True, False]


def test_stage6_fields_have_safe_defaults() -> None:
    """Aşama 6 alanları (yoğunluk, kararsızlık) olmayan eski analizler de geçerlidir."""
    from app.llm.fake import NEUTRAL_ANALYSIS

    result = MessageAnalysis.model_validate_json(NEUTRAL_ANALYSIS)
    assert (result.yogunluk, result.kararsizlik) == ("orta", False)
