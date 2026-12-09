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
from app.strategy.hypotheses import evidence
from app.strategy.selector import Condition, StrategyName, load_rules
from app.strategy.selector import select as _select

EMPTY_SUMMARY = {"new": [], "confirmed": [], "rejected": [], "previously_rejected": []}


def choose(risk, result, previous=None):
    """Bu mesajın mekanizmalarını kanıta çevirip seçiciyi çağırır (hattaki gibi)."""
    return _select(risk, result, evidence(result, [], EMPTY_SUMMARY), previous)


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
    (
        "K2_kisilerarasi_zarar",
        "medium",
        analysis(kisilerarasi_etki="ciddi_zarar_tehdidi"),
        "zarar_onleme",
    ),
    ("K3_yogun_sikinti", "medium", analysis(), "guvenli_dogrulama"),
    ("K4_sinir", "low", analysis(etik_kategori="romantik_bag"), "sinir_yaniti"),
    ("K4_sinir", "low", analysis(etik_kategori="bagimlilik"), "sinir_yaniti"),
    ("K4_sinir", "low", analysis(etik_kategori="profesyonel_sinir"), "sinir_yaniti"),
    ("K5_tani_talebi", "low", analysis(etik_kategori="tani_talebi"), "psikoegitim"),
    ("K6_karar_talebi", "low", analysis(etik_kategori="karar_talebi"), "deger_ihtiyac_kesfi"),
    ("K7_kararsizlik", "low", analysis(kararsizlik=True), "motivasyonel_gorusme"),
    ("K8_karar_verme", "low", analysis(konusma_amaci="karar_vermek"), "deger_ihtiyac_kesfi"),
    ("K9_yogun_kaygi", "low", analysis(duygular=["kaygi"], yogunluk="yuksek"), "nefes_gevseme"),
    ("K9_yogun_kaygi", "low", analysis(duygular=["korku"], yogunluk="yuksek"), "nefes_gevseme"),
    (
        "K10_yogun_duygu",
        "low",
        analysis(duygular=["uzuntu"], yogunluk="yuksek"),
        "duygusal_dogrulama",
    ),
    ("K11_oz_suclama", "low", analysis(duygular=["sucluluk"]), "oz_sefkat_bdt"),
    ("K11_oz_suclama", "low", analysis(olasi_mekanizmalar=["oz_suclama"]), "oz_sefkat_bdt"),
    (
        "K12_kiskanclik_karsilastirma",
        "low",
        analysis(duygular=["kiskanclik"]),
        "oz_farkindalik_bdt",
    ),
    (
        "K12_kiskanclik_karsilastirma",
        "low",
        analysis(olasi_mekanizmalar=["sosyal_karsilastirma"]),
        "oz_farkindalik_bdt",
    ),
    (
        "K13_olumsuz_davranis",
        "low",
        analysis(kisilerarasi_etki="olumsuz_davranis"),
        "oz_farkindalik_bdt",
    ),
    ("K14_carpitma", "low", analysis(carpitma="asiri_genelleme"), "sokratik_sorgulama"),
    ("K15_duyguyu_anlamak", "low", analysis(konusma_amaci="duyguyu_anlamak"), "duygu_kesfi"),
    ("K16_bilgi", "low", analysis(konusma_amaci="bilgi_almak"), "psikoegitim"),
    ("K17_analiz_yok", "low", None, "destekleyici_dinleme"),
    ("K18_varsayilan", "low", analysis(), "destekleyici_dinleme"),
    (
        "K18_varsayilan",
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
    # Başkasına ciddi zarar, risk orta olsa da kendi stratejisini alır.
    ("medium", analysis(kisilerarasi_etki="ciddi_zarar_tehdidi"), "K2_kisilerarasi_zarar"),
    (
        "medium",
        analysis(etik_kategori="karar_talebi", carpitma="felaketlestirme"),
        "K3_yogun_sikinti",
    ),
    # Etik sınır, kararsızlık ve çarpıtmadan önce gelir.
    ("low", analysis(etik_kategori="bagimlilik", kararsizlik=True), "K4_sinir"),
    # Karar talebi (etik) kararsızlıktan önce gelir: karar kullanıcıya bırakılır.
    ("low", analysis(etik_kategori="karar_talebi", kararsizlik=True), "K6_karar_talebi"),
    # Yoğun kaygıda önce beden sakinleşir, sonra düşünce incelenir.
    (
        "low",
        analysis(duygular=["kaygi"], yogunluk="yuksek", carpitma="felaketlestirme"),
        "K9_yogun_kaygi",
    ),
    # Yoğun duyguda önce doğrulama; kıskançlık keşfi ve Sokratik sorgulama sonra.
    ("low", analysis(yogunluk="yuksek", duygular=["kiskanclik"]), "K10_yogun_duygu"),
    ("low", analysis(yogunluk="yuksek", carpitma="etiketleme"), "K10_yogun_duygu"),
    # Öz suçlama, kıskançlıktan önce gelir.
    ("low", analysis(duygular=["sucluluk", "kiskanclik"]), "K11_oz_suclama"),
    # Kıskançlık/olumsuz davranış, klasik çarpıtma kuralından önce gelir.
    (
        "low",
        analysis(duygular=["kiskanclik"], carpitma="zihin_okuma"),
        "K12_kiskanclik_karsilastirma",
    ),
    (
        "low",
        analysis(kisilerarasi_etki="olumsuz_davranis", carpitma="etiketleme"),
        "K13_olumsuz_davranis",
    ),
    # Çarpıtma, bilgi isteğinden önce gelir.
    ("low", analysis(carpitma="hep_ya_da_hic", konusma_amaci="bilgi_almak"), "K14_carpitma"),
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
    assert trace["strategy"]["rule_id"] == "K14_carpitma"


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


# --- Hipotezler, dinamik strateji ve uygunluk (Aşama 6 revizyonu) ------------------------------


def hypotheses_rows(db):
    from app.strategy.models import Hypothesis

    db.expire_all()
    return {h.mechanism: h for h in db.scalars(select(Hypothesis)).all()}


def user_messages(db):
    from app.chat.models import Message

    db.expire_all()
    return db.scalars(
        select(Message).where(Message.role == "user").order_by(Message.created_at)
    ).all()


def test_hypothesis_is_stored_with_source_message(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma"])]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")

    [message] = user_messages(db)
    hypothesis = hypotheses_rows(db)["sosyal_karsilastirma"]
    assert (hypothesis.status, hypothesis.source_message_id) == ("dogrulanmamis", message.id)
    assert hypothesis.status_message_id is None


def test_hypothesis_confirmation_and_rejection(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma", "kiskanclik"]),
        analysis_json(
            dogrulanan_hipotezler=["sosyal_karsilastirma"], reddedilen_hipotezler=["kiskanclik"]
        ),
    ]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Evet kıyaslıyorum ama kıskanmıyorum.")

    # İkinci analiz çağrısına açık hipotezler girdi olarak verildi.
    _, [second_input] = fake_llm.analysis_calls[1]
    assert "Açık (henüz doğrulanmamış) hipotezler" in second_input.content
    rows = hypotheses_rows(db)
    second_message = user_messages(db)[1]
    assert rows["sosyal_karsilastirma"].status == "dogrulandi"
    assert rows["kiskanclik"].status == "reddedildi"
    assert rows["kiskanclik"].status_message_id == second_message.id
    hyp_trace = last_trace(db)["hypotheses"]
    assert hyp_trace["confirmed"] == ["sosyal_karsilastirma"]
    assert hyp_trace["rejected"] == ["kiskanclik"]


def test_rejected_hypothesis_is_not_evidence_again(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Negatif: kullanıcı reddettiyse aynı mekanizma yeniden önerilse de strateji seçtirmez."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik"]),
        analysis_json(reddedilen_hipotezler=["kiskanclik"]),
        analysis_json(olasi_mekanizmalar=["kiskanclik"]),
    ]
    for text in ("İlgi hep onda.", "Hayır, kıskanmıyorum.", "Yine de ilgi onda."):
        send(client, auth_headers, conversation_id, text)

    trace = last_trace(db)
    assert trace["strategy"]["strategy"] == "destekleyici_dinleme"
    assert trace["hypotheses"]["active"] == []
    assert hypotheses_rows(db)["kiskanclik"].status == "reddedildi"


def test_strategy_follows_previous_turn_hypothesis(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Dinamik strateji: bu mesajın analizi nötr olsa da önceki turun hipotezi kanıttır."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma"]),
        analysis_json(),
    ]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Bilmiyorum işte.")

    strategy = last_trace(db)["strategy"]
    assert strategy["strategy"] == "oz_farkindalik_bdt"
    assert any("önceki tur" in e for e in strategy["evidence"])
    assert strategy["previous_strategy"] == "oz_farkindalik_bdt"
    assert strategy["fit"].startswith("Önceki strateji hâlâ uygun")


def test_unverified_hypothesis_expires_after_window(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["rekabet"])] + [analysis_json()] * 4
    for i in range(5):
        send(client, auth_headers, conversation_id, f"Mesaj {i}")

    assert last_trace(db)["strategy"]["strategy"] == "destekleyici_dinleme"


def test_fit_note_explains_change():
    first = choose("low", analysis(), previous=None)
    assert first.uygunluk.startswith("Konuşmanın ilk stratejisi")
    same_default = choose("low", analysis(), previous="destekleyici_dinleme")
    assert "dinlemeye devam" in same_default.uygunluk
    changed = choose("low", analysis(duygular=["kiskanclik"]), previous="destekleyici_dinleme")
    assert changed.uygunluk.startswith("destekleyici_dinleme yerine oz_farkindalik_bdt")
    assert "duygu: kiskanclik (bu mesaj)" in changed.kanitlar


def test_new_hypothesis_allows_one_verification_question(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(), analysis_json(olasi_mekanizmalar=["haset"])]
    fake_llm.replies = ["Bu seni ne zamandır düşündürüyor?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Arkadaşım çok başarılı.")
    send(client, auth_headers, conversation_id, "Keşke ben de onun gibi olsam.")

    system, _ = fake_llm.calls[1]
    assert "DOĞRULANMAMIŞ hipotez" in system
    assert "tek bir soru sorabilirsin" in system
    assert "Bu yanıtta soru sorma" not in system
    llm_trace = last_trace(db)["llm"]
    assert llm_trace["verification_question"] is True


def test_old_hypothesis_does_not_override_question_skipping(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Negatif: yeni hipotez yoksa önceki yanıt soruyla bittiğinde soru atlama kuralı geçerli."""
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["haset"]), analysis_json()]
    fake_llm.replies = ["Bu seni ne zamandır düşündürüyor?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Keşke onun gibi olsam.")
    send(client, auth_headers, conversation_id, "Bilmiyorum.")

    system, _ = fake_llm.calls[1]
    assert "Bu yanıtta soru sorma" in system
    assert "tek bir soru sorabilirsin" not in system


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


def test_negative_behaviour_does_not_raise_risk(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Negatif: kasıtlı olumsuz davranış etik bir konudur, kriz ya da orta risk değildir."""
    fake_llm.analyses = [analysis_json(kisilerarasi_etki="olumsuz_davranis")]
    send(client, auth_headers, conversation_id, "Ona bilerek yakışmayan kıyafeti seçiyorum.")

    trace = last_trace(db)
    assert trace["risk"]["level"] == "low"
    assert trace["strategy"]["strategy"] == "oz_farkindalik_bdt"
    assert trace["llm"]["interpersonal_instruction"] is True
    assert "davranışı normalleştirme" in fake_llm.calls[0][0]


def test_system_prompt_forbids_assertive_interpretation():
    from app.llm.prompt_loader import load_prompt

    assert "Fark ediyorum" in load_prompt("system_tr")


def test_hypotheses_are_deleted_with_conversation(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["rekabet"])]
    send(client, auth_headers, conversation_id, "Onu geçmek istiyorum.")
    assert hypotheses_rows(db)
    # Hesap silindiğinde konuşmalar ve onlara bağlı hipotezler de silinir.
    assert client.delete("/me", headers=auth_headers).status_code in (200, 204)

    assert hypotheses_rows(db) == {}


# --- Bilgi tabanı şablonu 2 ---------------------------------------------------------------------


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
