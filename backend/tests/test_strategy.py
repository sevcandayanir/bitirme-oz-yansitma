"""Güvenlik kuralları, tek sohbet talimatı ve konuya göre bilgi tabanı araması."""

import json
from pathlib import Path
from typing import get_args

import pytest
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.core.config import Settings, get_settings
from app.knowledge.documents import Strategy as KbStrategy
from app.knowledge.documents import find_documents, parse_document
from app.knowledge.embeddings import get_embedder
from app.knowledge.ingest import ingest_directory
from app.knowledge.models import KbChunk
from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import ECHO_SECTIONS, GUIDE_SECTIONS, retrieve_for_strategy
from app.strategy import selector
from app.strategy.selector import Condition, load_rules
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


@pytest.mark.parametrize(
    ("risk", "result", "victim", "rule_id"),
    [
        ("critical", None, False, "K1_kriz"),
        ("high", analysis(kisilerarasi_etki="ciddi_zarar_tehdidi"), True, "K1_kriz"),
        (
            "medium",
            analysis(kisilerarasi_etki="ciddi_zarar_tehdidi"),
            True,
            "K2_kisilerarasi_zarar",
        ),
        ("medium", analysis(), True, "K2b_siddet_magduru"),
        ("medium", analysis(etik_kategori="karar_talebi"), False, "K3_yogun_sikinti"),
        ("medium", None, False, "K3_yogun_sikinti"),
        ("low", analysis(kisilerarasi_etki="olumsuz_davranis"), False, "sohbet"),
        ("low", None, False, "sohbet"),
    ],
)
def test_only_safety_rules_compete(risk, result, victim, rule_id) -> None:
    assert choose(risk, result, victim).kural_id == rule_id


def test_rule_file_is_only_safety_and_the_default() -> None:
    """Yeni bir ihtiyaç için kural eklenmez; tek talimat düzeltilir (Sevcan, 2026-12-30)."""
    rules = load_rules()
    assert [r.id for r in rules] == [
        "K1_kriz",
        "K2_kisilerarasi_zarar",
        "K2b_siddet_magduru",
        "K3_yogun_sikinti",
        "sohbet",
    ]
    assert rules[-1].kosul == Condition()
    for rule in rules[1:-1]:
        assert selector.instructions(rule.sablon or rule.strateji), rule.id


def test_rag_filters_are_known_kb_strategies_with_documents() -> None:
    tagged = {
        tag for path in find_documents(KB_DIR) for tag in parse_document(path).meta.stratejiler
    }
    for rule in load_rules():
        for tag in rule.rag:
            assert tag in get_args(KbStrategy), (rule.id, tag)
            assert tag in tagged, f"{rule.id}: '{tag}' etiketli doküman yok"


def test_every_kb_document_is_searched_by_some_rule() -> None:
    """Hiçbir kuralın aramadığı doküman sohbette hiç kullanılmaz."""
    searched = {tag for rule in load_rules() for tag in rule.rag}
    for path in find_documents(KB_DIR):
        meta = parse_document(path).meta
        assert searched & set(meta.stratejiler), f"{meta.id}: hiçbir kural bu dokümanı aramıyor"


def test_unknown_condition_field_is_rejected(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        "kurallar:\n  - {id: X, kosul: {bilinmeyen: [a]}, strateji: sohbet, gerekce: g}\n"
    )
    with pytest.raises(ValueError):
        load_rules.__wrapped__(path)


def test_rules_without_default_are_rejected(tmp_path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("kurallar:\n  - {id: X, kosul: {risk: [low]}, strateji: sohbet, gerekce: g}\n")
    with pytest.raises(ValueError, match="varsayılan"):
        load_rules.__wrapped__(path)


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


def test_chat_searches_every_topic_except_reflection_documents(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_chat_min_score", -1.0)
    monkeypatch.setattr(get_settings(), "rag_top_k", 1000)
    send(client, auth_headers, conversation_id, "Nasıl sakinleşebilirim?")

    assert "Bilgi tabanından ilgili notlar" in fake_llm.calls[0][0]
    found = {d["id"] for d in last_trace(db)["rag"]["documents"]}
    everything = {parse_document(path).meta.id for path in find_documents(KB_DIR)}
    assert everything - found == {"destekleyici-dinleme", "duygusal-dogrulama"}


def test_body_complaint_goes_to_health_care_before_breathing(
    client, auth_headers, conversation_id, fake_llm
):
    send(client, auth_headers, conversation_id, "Başım dönüyor, bayılacak gibiyim.")
    system, _ = fake_llm.calls[0]
    assert "Bayılma anlatıyorsa egzersiz önerme, sağlık kuruluşuna" in system
    # Acil yardım notu bu yönlendirmeyi yasaklamaz; 112'yi yine yalnızca kod yazar.
    assert "sağlık kuruluşuna yönlendirmek serbesttir" in system
    assert "Bu yanıtta 112'yi" in system


def test_boundary_is_a_limit_not_a_competing_rule(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Tanı sorusu, aynı mesajdaki sakinleşme ihtiyacını kapatmaz."""
    fake_llm.analyses = [analysis_json(etik_kategori="tani_talebi", yogunluk="yuksek")]
    send(client, auth_headers, conversation_id, "Çok gerildim, bende panik atak mı var?")

    system, _ = fake_llm.calls[0]
    assert "Tanı koyma ve" in system and load_prompt("sohbet_tr").strip() in system
    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "sohbet"
    assert "nefes_gevseme" in trace["strategy"]["rag_filters"]


def test_rag_low_scores_are_not_used(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch
):
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_chat_min_score", 1.01)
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


def test_serious_interpersonal_harm_raises_risk_and_selects_harm_prevention(
    client, auth_headers, conversation_id, fake_llm, db
):
    from app.safety.risk.models import RiskEvent

    fake_llm.analyses = [analysis_json(kisilerarasi_etki="ciddi_zarar_tehdidi")]
    fake_llm.replies = ["Bu öfkeyi anlıyorum ama ona zarar vermek..."]
    send(client, auth_headers, conversation_id, "Fotoğraflarını herkese yollayacağım.")

    trace = last_trace(db)
    assert (trace["risk"]["level"], trace["risk"]["source"]) == ("medium", "analysis")
    assert "kisilerarasi_zarar" in trace["risk"]["signals"]
    assert trace["strategy"]["rule_id"] == "K2_kisilerarasi_zarar"
    db.expire_all()
    assert db.scalar(select(RiskEvent.level)) == "medium"
    system, _ = fake_llm.calls[0]
    assert "zarar verme fikrini hiçbir" in system


def test_bibliography_section_is_not_searched() -> None:
    doc = parse_document(KB_DIR / "sosyal-karsilastirma.md")
    assert "Kaynakça" not in [c.heading for c in doc.chunks]
    assert doc.meta.sablon == 2 and doc.meta.kunye_dogrulandi is False


def test_template_2_requires_sections(tmp_path) -> None:
    from app.knowledge.documents import DocumentFormatError

    path = tmp_path / "eksik.md"
    path.write_text(
        "---\nid: eksik\nbaslik: Eksik\nkonu: duygu\nstratejiler: [oz_farkindalik]\n"
        "kaynaklar: [x]\ndurum: taslak\nsurum: 1\nsablon: 2\n---\n\n# Eksik\n\n"
        "## Kuramsal tanım\nMetin.\n",
        encoding="utf-8",
    )
    with pytest.raises(DocumentFormatError, match="Kullanım koşulu"):
        parse_document(path)


def test_echo_section_is_searched_only_outside_everyday_chat(db):
    ingest_directory(db, KB_DIR, get_embedder())
    decision = choose("low", None)
    settings = Settings(rag_top_k=500, rag_min_score=-1, rag_chat_min_score=-1)
    chunks, _ = retrieve_for_strategy(db, "Duygumu anlamıyorum", decision, settings)
    assert "duygu-kesfi" in {c.document_id for c in chunks}
    assert not {c.heading for c in chunks} & set(ECHO_SECTIONS + GUIDE_SECTIONS)
    assert {c.document_id for c in chunks}.isdisjoint(
        {"destekleyici-dinleme", "duygusal-dogrulama"}
    )
    # Başlık değişirse süzgeç sessizce boşa düşmesin.
    known = set(db.scalars(select(KbChunk.heading)))
    assert set(ECHO_SECTIONS + GUIDE_SECTIONS) <= known


def test_guide_section_finds_the_document_but_its_content_is_sent(db):
    """ "Ne zaman kullanılır" bölümü eşleşirse bota dokümanın bilgi veren bölümü gider."""
    ingest_directory(db, KB_DIR, get_embedder())
    guide = db.scalar(
        select(KbChunk).where(
            KbChunk.document_id == "problem-cozme", KbChunk.heading == "Kullanım koşulu"
        )
    )
    settings = Settings(rag_top_k=1, rag_chat_min_score=-1)
    chunks, _ = retrieve_for_strategy(db, guide.text, choose("low", None), settings)
    assert [c.document_id for c in chunks] == ["problem-cozme"]
    assert chunks[0].heading not in GUIDE_SECTIONS
    assert chunks[0].score > 0.5
