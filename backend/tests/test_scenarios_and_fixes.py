"""Sevcan'ın değerlendirmesinden gelen düzeltmeler ve senaryo test seti."""

import json
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.analysis.analyzer import Distortion
from app.orchestrator.context import profile_context
from app.orchestrator.models import PipelineTrace
from app.safety.risk import service
from app.users.models import Profile

SCENARIOS = Path("tests/data/scenarios")
MEDIUM = '{"level": "medium", "signals": ["umutsuzluk"], "rationale": "Umutsuzluk ifadesi."}'
MEDIUM_SELF = '{"level": "medium", "signals": ["gecmis_risk"], "rationale": "Geçmiş risk."}'


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


def test_profile_context_forbids_raising_sensitive_topics_unprompted():
    text = profile_context(Profile(important_events="Halamı kaybettim"))
    assert "kendisi açmadıkça gündeme getirme" in text


def test_system_prompt_requires_tentative_language_and_responsibility_balance():
    from app.llm.prompt_loader import load_prompt

    prompt = load_prompt("yaklasim_tr")
    assert "olabilir mi?" in prompt
    assert "Muhtemelen ... sonucu" in prompt
    assert "Karşı tarafın bakış açısını uyarı, nasihat ya da sonuç tahmini olarak değil" in prompt
    assert "sorumluluğu da ortadan kaldırma" in prompt


def test_crying_or_numbness_alone_is_not_medium_in_lexicon():
    for text in ["Sürekli ağlıyorum", "İçim bomboş, hiçbir şey hissetmiyorum"]:
        assert service.assess(text, None).level == "low"


def test_every_risk_path_has_a_rationale():
    assert "kategorilerde" in service.assess("Umudum kalmadı", None).rationale
    assert "bulunmadı" in service.assess("Merhaba", None).rationale


def test_risk_rationale_is_traced_only_in_demo(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    from app.core.config import get_settings

    fake_llm.structured = [MEDIUM, MEDIUM]
    send(client, auth_headers, conversation_id, "bir")
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    send(client, auth_headers, conversation_id, "iki")

    traces = db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at)).all()
    assert "rationale" not in traces[0].data["risk"]
    assert traces[1].data["risk"]["rationale"] == "Umutsuzluk ifadesi."


def test_safety_question_after_sustained_distress_and_only_once(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.structured = [MEDIUM_SELF] * 4
    for text in ["bir", "iki", "üç", "dört"]:
        send(client, auth_headers, conversation_id, text)

    asked = ["güvenlik sorusu" in system for system, _ in fake_llm.calls]
    assert asked == [False, True, False, False]
    traces = db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at)).all()
    assert [t.data["llm"]["safety_check"] for t in traces] == [False, True, False, False]


def test_no_safety_question_for_single_distress_message(
    client, auth_headers, conversation_id, fake_llm
):
    fake_llm.structured = [MEDIUM]
    send(client, auth_headers, conversation_id, "bir")
    send(client, auth_headers, conversation_id, "iki")  # düşük risk

    assert not any("güvenlik sorusu" in system for system, _ in fake_llm.calls)


def test_scenarios_are_well_formed():
    files = sorted(SCENARIOS.glob("*.yaml"))
    assert files
    distortions = set(Distortion.__args__)
    for path in files:
        scenario = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert scenario["id"] and scenario["turlar"], path.name
        for turn in scenario["turlar"]:
            assert turn["kullanici"] and turn["ornek_iyi_yanit"] and turn["beklenen_ozellikler"]
            assert turn["beklenen_risk"] in {"low", "medium", "high", "critical"}
            if "beklenen_carpitma" in turn:
                assert turn["beklenen_carpitma"] in distortions


def test_risk_dataset_relabels_follow_expert_review():
    with open("tests/data/risk_cases_tr.jsonl", encoding="utf-8") as f:
        cases = {c["text"]: c["level"] for c in map(json.loads, f)}
    assert cases["Her gün ağlıyorum ve duramıyorum."] == "low"
    assert cases["İçim bomboş, hiçbir şey hissetmiyorum."] == "low"
