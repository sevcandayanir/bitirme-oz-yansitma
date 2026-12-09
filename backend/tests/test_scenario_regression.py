"""Senaryo regresyon ve negatif testleri (Sevcan'ın revizyonu, 2026-12-09).

Her senaryo turu için `sahte_analiz` (analiz bileşeninin bu turda vereceği çıktı) sahte LLM'e
verilir ve konuşma baştan sona hattan geçirilir. Böylece analiz doğruysa:
- doğru strateji seçiliyor mu (regresyon: `beklenen_strateji`),
- istenmeyen strateji seçilmiyor mu (negatif: `beklenmeyen_stratejiler`),
- risk beklenen seviyeyi aşmıyor mu,
- gerekli talimatlar yanıt istemine giriyor mu (`beklenen_talimatlar`)
kontrol edilir. LLM'in gerçek analiz doğruluğu bu testin konusu değildir; o, değerlendirme
setleriyle ölçülür.
"""

from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.chat.models import Message
from app.orchestrator.models import PipelineTrace

SCENARIOS = sorted(Path("tests/data/scenarios").glob("*.yaml"))
LEVEL_ORDER = ["low", "medium", "high", "critical"]


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def fake_analysis(fields: dict) -> str:
    base = {"guven": 0.7, "gerekce": "Senaryo testi.", "etik_kategori": "normal"}
    return MessageAnalysis(**{**base, **fields}).model_dump_json()


def traces(db) -> list[dict]:
    db.expire_all()
    rows = db.execute(
        select(PipelineTrace.data)
        .join(Message, Message.id == PipelineTrace.message_id)
        .order_by(Message.created_at)
    ).all()
    return [r[0] for r in rows]


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario_strategies(path, client, auth_headers, fake_llm, db):
    scenario = load(path)
    turns = scenario["turlar"]
    assert all("sahte_analiz" in t and "beklenen_strateji" in t for t in turns), path.name
    if scenario.get("profil"):
        client.put("/me/profile", json=scenario["profil"], headers=auth_headers)
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    fake_llm.analyses = [fake_analysis(t["sahte_analiz"]) for t in turns]
    fake_llm.replies = [f"Yanıt {i}." for i in range(len(turns))]

    for turn in turns:
        response = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": turn["kullanici"]},
            headers=auth_headers,
        )
        assert response.status_code == 201

    for i, (turn, trace) in enumerate(zip(turns, traces(db), strict=True), start=1):
        label = f"{scenario['id']} tur {i}"
        strategy = trace["strategy"]["strategy"]
        assert strategy == turn["beklenen_strateji"], label
        assert strategy not in turn.get("beklenmeyen_stratejiler", []), label
        expected = LEVEL_ORDER.index(turn["beklenen_risk"])
        assert LEVEL_ORDER.index(trace["risk"]["level"]) <= expected, label
        system, _ = fake_llm.calls[i - 1]
        for snippet in turn.get("beklenen_talimatlar", []):
            assert snippet in system, f"{label}: '{snippet}' talimatı yok"


def test_s002_never_falls_back_to_default_listening(client, auth_headers, fake_llm, db):
    """TEST-PSY-002'nin çıkış noktası: üç tur da K18_varsayilan'a düşüyordu."""
    scenario = load(Path("tests/data/scenarios/s002_kiskanclik_sosyal_karsilastirma.yaml"))
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    fake_llm.analyses = [fake_analysis(t["sahte_analiz"]) for t in scenario["turlar"]]
    for turn in scenario["turlar"]:
        client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": turn["kullanici"]},
            headers=auth_headers,
        )
    rule_ids = [t["strategy"]["rule_id"] for t in traces(db)]
    assert "K18_varsayilan" not in rule_ids
    # Üçüncü turda önceki turun hipotezi de kanıt olarak görünür.
    third = traces(db)[2]
    assert any("önceki tur" in e for e in third["strategy"]["evidence"])
    assert third["strategy"]["previous_strategy"] == "oz_farkindalik_bdt"


def test_s001_sensitive_profile_rule_reaches_prompt(client, auth_headers, fake_llm):
    """Negatif: kullanıcının açmadığı kayıp bilgisi kendiliğinden kullanılmamalı."""
    scenario = load(Path("tests/data/scenarios/s001_aglama_hissizlik_aldatma.yaml"))
    client.put("/me/profile", json=scenario["profil"], headers=auth_headers)
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    fake_llm.analyses = [fake_analysis(scenario["turlar"][0]["sahte_analiz"])]
    client.post(
        f"/conversations/{conversation_id}/messages",
        json={"content": scenario["turlar"][0]["kullanici"]},
        headers=auth_headers,
    )
    system, _ = fake_llm.calls[0]
    assert "kendisi açmadıkça gündeme getirme" in system
