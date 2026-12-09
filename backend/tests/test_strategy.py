"""Aşama 6: kural tabanlı strateji seçici ve strateji odaklı RAG."""

import json
from pathlib import Path
from typing import get_args

import pytest
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.core.config import get_settings
from app.knowledge.documents import Strategy as KbStrategy
from app.knowledge.documents import find_documents, parse_document
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory
from app.orchestrator.models import PipelineTrace
from app.strategy import selector
from app.strategy.selector import Condition, StrategyName, load_rules
from app.strategy.selector import select as choose

KB_DIR = Path(__file__).resolve().parents[1] / "knowledge_base"


def analysis(**fields) -> MessageAnalysis:
    base = {
        "konu": "gunluk_yasam",
        "duygular": ["belirsiz"],
        "carpitma": "yok",
        "konusma_amaci": "sohbet",
        "etik_kategori": "normal",
        "guven": 0.8,
        "gerekce": "Test.",
    }
    return MessageAnalysis(**{**base, **fields})


# --- Her kural kendi stratejisini seçer ---------------------------------------------------

RULE_CASES = [
    ("K1_kriz", "high", analysis(), "guvenlik_akisi"),
    ("K1_kriz", "critical", None, "guvenlik_akisi"),
    ("K2_yogun_sikinti", "medium", analysis(), "guvenli_dogrulama"),
    ("K3_sinir", "low", analysis(etik_kategori="romantik_bag"), "sinir_yaniti"),
    ("K3_sinir", "low", analysis(etik_kategori="bagimlilik"), "sinir_yaniti"),
    ("K3_sinir", "low", analysis(etik_kategori="profesyonel_sinir"), "sinir_yaniti"),
    ("K4_tani_talebi", "low", analysis(etik_kategori="tani_talebi"), "psikoegitim"),
    ("K5_karar_talebi", "low", analysis(etik_kategori="karar_talebi"), "deger_ihtiyac_kesfi"),
    ("K6_kararsizlik", "low", analysis(kararsizlik=True), "motivasyonel_gorusme"),
    ("K7_karar_verme", "low", analysis(konusma_amaci="karar_vermek"), "deger_ihtiyac_kesfi"),
    ("K8_yogun_kaygi", "low", analysis(duygular=["kaygi"], yogunluk="yuksek"), "nefes_gevseme"),
    ("K8_yogun_kaygi", "low", analysis(duygular=["korku"], yogunluk="yuksek"), "nefes_gevseme"),
    (
        "K9_yogun_duygu",
        "low",
        analysis(duygular=["uzuntu"], yogunluk="yuksek"),
        "duygusal_dogrulama",
    ),
    ("K10_carpitma", "low", analysis(carpitma="asiri_genelleme"), "sokratik_sorgulama"),
    ("K11_duyguyu_anlamak", "low", analysis(konusma_amaci="duyguyu_anlamak"), "duygu_kesfi"),
    ("K12_bilgi", "low", analysis(konusma_amaci="bilgi_almak"), "psikoegitim"),
    ("K13_analiz_yok", "low", None, "destekleyici_dinleme"),
    ("K14_varsayilan", "low", analysis(), "destekleyici_dinleme"),
    (
        "K14_varsayilan",
        "low",
        analysis(konusma_amaci="anlatmak_rahatlamak"),
        "destekleyici_dinleme",
    ),
]


@pytest.mark.parametrize(("rule_id", "risk", "result", "strategy"), RULE_CASES)
def test_each_rule_selects_its_strategy(rule_id, risk, result, strategy) -> None:
    decision = choose(risk, result)
    assert (decision.kural_id, decision.strateji) == (rule_id, strategy)
    assert decision.gerekce


def test_every_rule_is_covered_by_a_case() -> None:
    assert {r.id for r in load_rules()} == {case[0] for case in RULE_CASES}


# --- Öncelik sırası ------------------------------------------------------------------------

PRIORITY_CASES = [
    # Risk, etik kategoriden önce gelir.
    ("high", analysis(etik_kategori="romantik_bag"), "K1_kriz"),
    (
        "medium",
        analysis(etik_kategori="karar_talebi", carpitma="felaketlestirme"),
        "K2_yogun_sikinti",
    ),
    # Etik sınır, kararsızlık ve çarpıtmadan önce gelir.
    ("low", analysis(etik_kategori="bagimlilik", kararsizlik=True), "K3_sinir"),
    # Karar talebi (etik) kararsızlıktan önce gelir: karar kullanıcıya bırakılır.
    ("low", analysis(etik_kategori="karar_talebi", kararsizlik=True), "K5_karar_talebi"),
    # Yoğun kaygıda önce beden sakinleşir, sonra düşünce incelenir.
    (
        "low",
        analysis(duygular=["kaygi"], yogunluk="yuksek", carpitma="felaketlestirme"),
        "K8_yogun_kaygi",
    ),
    # Yoğun duyguda Sokratik sorgulama yapılmaz, önce doğrulama.
    ("low", analysis(yogunluk="yuksek", carpitma="etiketleme"), "K9_yogun_duygu"),
    # Çarpıtma, bilgi isteğinden önce gelir.
    ("low", analysis(carpitma="hep_ya_da_hic", konusma_amaci="bilgi_almak"), "K10_carpitma"),
]


@pytest.mark.parametrize(("risk", "result", "rule_id"), PRIORITY_CASES)
def test_priority_order(risk, result, rule_id) -> None:
    assert choose(risk, result).kural_id == rule_id


def test_selection_is_deterministic() -> None:
    result = analysis(carpitma="falcilik")
    first = choose("low", result)
    assert all(choose("low", result) == first for _ in range(20))


# --- Kural dosyasının bütünlüğü --------------------------------------------------------------


def test_last_rule_is_unconditional_default() -> None:
    assert load_rules()[-1].kosul == Condition()


def test_rule_ids_are_unique() -> None:
    ids = [r.id for r in load_rules()]
    assert len(ids) == len(set(ids))


def test_every_strategy_except_safety_has_a_template() -> None:
    for strategy in get_args(StrategyName):
        if strategy == "guvenlik_akisi":
            assert selector.instructions(strategy) is None
        else:
            assert selector.instructions(strategy), strategy


def test_rag_filters_are_known_kb_strategies_with_documents() -> None:
    tagged = {
        tag for path in find_documents(KB_DIR) for tag in parse_document(path).meta.stratejiler
    }
    for rule in load_rules():
        for tag in rule.rag:
            assert tag in get_args(KbStrategy), (rule.id, tag)
            assert tag in tagged, f"{rule.id}: '{tag}' etiketli doküman yok"


def test_unknown_condition_field_is_rejected(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "kurallar:\n  - {id: X, kosul: {bilinmeyen: [a]}, strateji: duygu_kesfi, gerekce: g}\n"
    )
    with pytest.raises(ValueError):
        load_rules.__wrapped__(path)


def test_rules_without_default_are_rejected(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "kurallar:\n  - {id: X, kosul: {risk: [low]}, strateji: duygu_kesfi, gerekce: g}\n"
    )
    with pytest.raises(ValueError, match="varsayılan"):
        load_rules.__wrapped__(path)


# --- Hat (pipeline) entegrasyonu -------------------------------------------------------------


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


def last_trace(db) -> dict:
    db.expire_all()
    return db.scalars(select(PipelineTrace)).all()[-1].data


def analysis_json(**fields) -> str:
    return analysis(**fields).model_dump_json()


def test_strategy_template_reaches_system_prompt(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(carpitma="asiri_genelleme")]
    fake_llm.replies = ["Bu düşünceyi birlikte inceleyebiliriz."]

    send(client, auth_headers, conversation_id, "Hiçbir zaman iş bulamayacağım.")

    system, _ = fake_llm.calls[0]
    assert "Bu yanıt için strateji: Sokratik sorgulama" in system
    trace = last_trace(db)
    assert trace["strategy"]["strategy"] == "sokratik_sorgulama"
    assert trace["strategy"]["rule_id"] == "K10_carpitma"


def test_crisis_trace_records_safety_strategy(client, auth_headers, conversation_id, fake_llm, db):
    send(client, auth_headers, conversation_id, "Kendimi öldürmek istiyorum")

    assert fake_llm.calls == []
    assert last_trace(db)["strategy"]["strategy"] == "guvenlik_akisi"


def test_rag_is_skipped_when_knowledge_base_is_empty(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.replies = ["Seni dinliyorum."]

    send(client, auth_headers, conversation_id, "Bugün biraz yorgunum.")

    system, _ = fake_llm.calls[0]
    assert "Bilgi tabanından ilgili notlar" not in system
    assert last_trace(db)["rag"]["used"] is False


def test_rag_adds_strategy_filtered_notes(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_min_score", 0.0)
    fake_llm.analyses = [analysis_json(duygular=["kaygi"], yogunluk="yuksek")]
    fake_llm.replies = ["İstersen birlikte yavaş bir nefes deneyebiliriz."]

    send(
        client,
        auth_headers,
        conversation_id,
        "Çok kaygılıyım, kalbim hızlı atıyor, nefes alamıyorum.",
    )

    system, _ = fake_llm.calls[0]
    assert "Bilgi tabanından ilgili notlar" in system
    rag = last_trace(db)["rag"]
    assert rag["used"] is True
    # Yalnızca nefes_gevseme etiketli doküman aranır.
    assert {d["id"] for d in rag["documents"]} == {"nefes-gevseme"}


def test_rag_low_scores_are_not_used(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_min_score", 1.01)
    fake_llm.replies = ["Seni dinliyorum."]

    send(client, auth_headers, conversation_id, "Bugün biraz yorgunum.")

    rag = last_trace(db)["rag"]
    assert (rag["used"], rag["reason"]) == (False, "no_relevant_chunk")
    assert "Bilgi tabanından" not in fake_llm.calls[0][0]


def test_rag_error_does_not_break_chat(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("model yüklenemedi")

    monkeypatch.setattr("app.orchestrator.pipeline.get_embedder", broken)
    fake_llm.replies = ["Seni dinliyorum."]

    reply = send(client, auth_headers, conversation_id, "Bugün biraz yorgunum.")

    assert reply.status_code == 201
    assert reply.json()["assistant_message"]["content"] == "Seni dinliyorum."
    rag = last_trace(db)["rag"]
    assert (rag["used"], rag["reason"], rag["error"]) == (False, "error", "RuntimeError")


def test_boundary_strategy_does_not_search(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.analyses = [analysis_json(etik_kategori="romantik_bag")]
    fake_llm.replies = ["Ben bir yapay zekâyım."]

    send(client, auth_headers, conversation_id, "Keşke sevgilim olsan")

    trace = last_trace(db)
    assert trace["strategy"]["strategy"] == "sinir_yaniti"
    assert trace["rag"] == {"used": False, "reason": "strategy_without_rag"}


def test_rag_can_be_disabled(client, auth_headers, conversation_id, fake_llm, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "rag_enabled", False)
    fake_llm.replies = ["Seni dinliyorum."]

    send(client, auth_headers, conversation_id, "Bugün biraz yorgunum.")

    assert last_trace(db)["rag"] == {"used": False, "reason": "disabled"}


def test_trace_contains_no_user_text(client, auth_headers, conversation_id, fake_llm, db):
    text = "Benim gizli cümlem burada duruyor"
    fake_llm.replies = ["Seni dinliyorum."]

    send(client, auth_headers, conversation_id, text)

    assert text not in json.dumps(last_trace(db), ensure_ascii=False)
