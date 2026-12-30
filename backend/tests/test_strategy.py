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
from app.strategy import bdt_flow, selector
from app.strategy.hypotheses import Evidence
from app.strategy.selector import Condition, StrategyName, load_rules
from app.strategy.selector import select as _select


def as_evidence(result, basis="ifade_edilen_duygu"):
    """Analizdeki mekanizmaları dayanaklı kanıta çevirir (birim testler için)."""
    if result is None:
        return []
    return [Evidence(m, "dogrulanmamis", "bu_mesaj", basis) for m in result.olasi_mekanizmalar]


def choose(
    risk, result, previous=None, listening=False, previous_rule=None, bdt_phase=None, victim=False
):
    return _select(
        risk,
        result,
        as_evidence(result),
        previous,
        listening_mode=listening,
        previous_rule=previous_rule,
        bdt_phase=bdt_phase,
        victim=victim,
    )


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

BDT_CASE_PHASES = {
    "K16_bdt": "dusunce",
}

RULE_CASES = [
    ("K1_kriz", "high", analysis(), "guvenlik_akisi"),
    ("K1_kriz", "critical", None, "guvenlik_akisi"),
    (
        "K2_kisilerarasi_zarar",
        "medium",
        analysis(kisilerarasi_etki="ciddi_zarar_tehdidi"),
        "zarar_onleme",
    ),
    ("K2b_siddet_magduru", "low", analysis(carpitma="etiketleme"), "guvenli_dogrulama"),
    ("K3_yogun_sikinti", "medium", analysis(), "guvenli_dogrulama"),
    ("K4_sinir", "low", analysis(etik_kategori="romantik_bag"), "sinir_yaniti"),
    ("K4_sinir", "low", analysis(etik_kategori="bagimlilik"), "sinir_yaniti"),
    ("K4_sinir", "low", analysis(etik_kategori="profesyonel_sinir"), "sinir_yaniti"),
    ("K5_tani_talebi", "low", analysis(etik_kategori="tani_talebi"), "psikoegitim"),
    ("K6_karar_talebi", "low", analysis(etik_kategori="karar_talebi"), "deger_ihtiyac_kesfi"),
    ("K8_kararsizlik", "low", analysis(kararsizlik=True), "motivasyonel_gorusme"),
    ("K9_karar_verme", "low", analysis(konusma_amaci="karar_vermek"), "deger_ihtiyac_kesfi"),
    ("K10_yogun_kaygi", "low", analysis(duygular=["kaygi"], yogunluk="yuksek"), "nefes_gevseme"),
    ("K10_yogun_kaygi", "low", analysis(duygular=["korku"], yogunluk="yuksek"), "nefes_gevseme"),
    (
        "K11_yogun_duygu",
        "low",
        analysis(duygular=["uzuntu"], yogunluk="yuksek"),
        "duygusal_dogrulama",
    ),
    ("K12_oz_suclama", "low", analysis(duygular=["sucluluk"]), "oz_sefkat_bdt"),
    ("K12_oz_suclama", "low", analysis(olasi_mekanizmalar=["oz_suclama"]), "oz_sefkat_bdt"),
    (
        "K13_kiskanclik_karsilastirma",
        "low",
        analysis(duygular=["kiskanclik"]),
        "oz_farkindalik_bdt",
    ),
    (
        "K13_kiskanclik_karsilastirma",
        "low",
        analysis(olasi_mekanizmalar=["sosyal_karsilastirma"]),
        "oz_farkindalik_bdt",
    ),
    (
        "K15_olumsuz_davranis",
        "low",
        analysis(kisilerarasi_etki="olumsuz_davranis"),
        "oz_farkindalik_bdt",
    ),
    ("K16_bdt", "low", analysis(carpitma="asiri_genelleme"), "oz_farkindalik_bdt"),
    ("K17_duyguyu_anlamak", "low", analysis(konusma_amaci="duyguyu_anlamak"), "duygu_kesfi"),
    ("K18_bilgi", "low", analysis(konusma_amaci="bilgi_almak"), "psikoegitim"),
    ("K19_analiz_yok", "low", None, "destekleyici_dinleme"),
    ("K20_varsayilan", "low", analysis(), "destekleyici_dinleme"),
    (
        "K20_varsayilan",
        "low",
        analysis(konusma_amaci="anlatmak_rahatlamak"),
        "destekleyici_dinleme",
    ),
]


RULE_CASES += [
    ("K12b_celiskili_duygu", "low", analysis(celiskili_duygu=True), "duygusal_dogrulama"),
    ("K14b_soylenen_ofke", "low", analysis(duygular=["ofke"]), "duygu_kesfi"),
    (
        "K15b_davranis_dogrulama",
        "low",
        analysis(kisilerarasi_etki="olumsuz_davranis"),
        "oz_farkindalik_bdt",
    ),
    ("K7_dinleme_modu", "low", analysis(carpitma="etiketleme"), "destekleyici_dinleme"),
    (
        "K14_kizginlik",
        "low",
        analysis(olasi_mekanizmalar=["birikmis_kizginlik"]),
        "duygu_kesfi",
    ),
]


@pytest.mark.parametrize(("rule_id", "risk", "result", "strategy"), RULE_CASES)
def test_each_rule_selects_its_strategy(rule_id, risk, result, strategy) -> None:
    decision = choose(
        risk,
        result,
        listening=rule_id == "K7_dinleme_modu",
        previous_rule="K15_olumsuz_davranis" if rule_id == "K15b_davranis_dogrulama" else None,
        bdt_phase=BDT_CASE_PHASES.get(rule_id),
        victim=rule_id == "K2b_siddet_magduru",
    )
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
        "K10_yogun_kaygi",
    ),
    # Yoğun duyguda önce doğrulama; kıskançlık keşfi ve Sokratik sorgulama sonra.
    ("low", analysis(yogunluk="yuksek", duygular=["kiskanclik"]), "K11_yogun_duygu"),
    ("low", analysis(yogunluk="yuksek", carpitma="etiketleme"), "K11_yogun_duygu"),
    # Öz suçlama, kıskançlıktan önce gelir.
    ("low", analysis(duygular=["sucluluk", "kiskanclik"]), "K12_oz_suclama"),
    # Kıskançlık/olumsuz davranış, klasik çarpıtma kuralından önce gelir.
    (
        "low",
        analysis(duygular=["kiskanclik"], carpitma="zihin_okuma"),
        "K13_kiskanclik_karsilastirma",
    ),
    (
        "low",
        analysis(kisilerarasi_etki="olumsuz_davranis", carpitma="zihin_okuma"),
        "K15_olumsuz_davranis",
    ),
    # Soru soran kullanıcıya önce cevap verilir.
    ("low", analysis(carpitma="hep_ya_da_hic", konusma_amaci="bilgi_almak"), "K18_bilgi"),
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


# Yeni BDT dokümanları (PR #10): hangi kural hangi etiketi arar. Etiket listesi geniş tutulmaz;
# kriz, yoğun duygu, dinleme ve sınır kuralları bu dokümanları aramaz.
NEW_KB_TAGS = {
    "K18_bilgi": {"davranissal_aktivasyon", "problem_cozme"},
    "K9_karar_verme": {"problem_cozme"},
    "K6_karar_talebi": {"problem_cozme"},
}


@pytest.mark.parametrize("rule_id", sorted(NEW_KB_TAGS))
def test_rules_search_new_bdt_documents(rule_id) -> None:
    rule = next(r for r in load_rules() if r.id == rule_id)
    assert NEW_KB_TAGS[rule_id] <= set(rule.rag)


def test_only_the_small_step_searches_action_documents() -> None:
    action = {"davranissal_aktivasyon", "problem_cozme"}
    assert {name for name, step in bdt_flow.STEPS.items() if action & set(step.rag)} == {"adim"}


def test_action_documents_are_not_searched_in_safety_or_listening_rules() -> None:
    action_tags = {"davranissal_aktivasyon", "problem_cozme"}
    allowed = set(NEW_KB_TAGS)
    for rule in load_rules():
        if action_tags & set(rule.rag):
            assert rule.id in allowed, rule.id


def test_every_kb_document_is_searched_by_some_rule() -> None:
    """Hiçbir kuralın aramadığı doküman sohbette hiç kullanılmaz."""
    # BDT adımlarının etiketleri kuralda değil adımın kendisindedir.
    searched = {tag for source in (*load_rules(), *bdt_flow.STEPS.values()) for tag in source.rag}
    for path in find_documents(KB_DIR):
        meta = parse_document(path).meta
        assert searched & set(meta.stratejiler), f"{meta.id}: hiçbir kural bu dokümanı aramıyor"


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
    fake_llm.analyses = [analysis_json(kararsizlik=True)]

    send(client, auth_headers, conversation_id, "Kalsam mı gitsem mi bilemiyorum.")

    system, _ = fake_llm.calls[0]
    assert selector.instructions("motivasyonel_gorusme") in system
    trace = last_trace(db)
    assert trace["strategy"]["strategy"] == "motivasyonel_gorusme"
    assert trace["strategy"]["rule_id"] == "K8_kararsizlik"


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


PANIC = {"olasi_duygular": ["kaygi"], "yogunluk": "yuksek"}


@pytest.mark.parametrize(
    ("text", "fields", "rule_id"),
    [
        ("Kalbim çok hızlı atıyor, nefes alamıyorum.", PANIC, "K10_yogun_kaygi"),
        ("Nasıl sakinleşebilirim?", {"konusma_amaci": "bilgi_almak"}, "K18_bilgi"),
    ],
)
def test_breathing_notes_reach_unnamed_anxiety_and_calming_questions(
    client, auth_headers, conversation_id, fake_llm, db, monkeypatch, text, fields, rule_id
):
    ingest_directory(db, KB_DIR, get_embedder())
    monkeypatch.setattr(get_settings(), "rag_min_score", 0.0)
    fake_llm.analyses = [analysis_json(**fields)]
    send(client, auth_headers, conversation_id, text)

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == rule_id
    assert "nefes_gevseme" in trace["strategy"]["rag_filters"]
    # Sahte embedding anlamı ölçmez; K18'de hangi dokümanın geleceğini gerçek model belirler.
    if rule_id == "K10_yogun_kaygi":
        assert {d["id"] for d in trace["rag"]["documents"]} == {"nefes-gevseme"}
    # Tahmin edilen kaygı söylenmiş sayılmaz.
    assert trace["analysis"]["duygular"] == ["belirsiz"]


def test_guessed_anxiety_changes_neither_medium_risk_nor_listening():
    guessed = analysis(**PANIC)
    assert choose("low", guessed).kanitlar[-1] == "tahmin edilen duygu: kaygi"
    assert choose("medium", guessed).kural_id == "K3_yogun_sikinti"
    assert choose("low", guessed, listening=True).kural_id == "K7_dinleme_modu"
    calm = analysis(olasi_duygular=["kaygi"])
    assert choose("low", calm).kural_id == "K20_varsayilan"


def test_body_complaint_is_sent_to_health_care_before_an_exercise(
    client, auth_headers, conversation_id, fake_llm
):
    fake_llm.analyses = [analysis_json(**PANIC)]
    send(client, auth_headers, conversation_id, "Başım dönüyor, bayılacak gibiyim.")

    system, _ = fake_llm.calls[0]
    template = selector.instructions("nefes_gevseme")
    assert template in system
    assert template.index("sağlık kuruluşuna başvur") < template.index("nefes egzersizi öner")
    # Acil yardım notu bu yönlendirmeyi yasaklamaz; 112'yi yine yalnızca kod yazar.
    assert "sağlık kuruluşuna yönlendirmek serbesttir" in system
    assert "Bu yanıtta 112'yi" in system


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


def hypothesis_events(db):
    from app.strategy.models import Hypothesis, HypothesisEvent

    db.expire_all()
    return db.execute(
        select(Hypothesis.mechanism, HypothesisEvent)
        .join(HypothesisEvent, HypothesisEvent.hypothesis_id == Hypothesis.id)
        .order_by(HypothesisEvent.created_at)
    ).all()


def assistant_messages(db):
    from app.chat.models import Message

    db.expire_all()
    return db.scalars(
        select(Message).where(Message.role == "assistant").order_by(Message.created_at)
    ).all()


def test_confirmation_only_by_explicit_answer_to_asked_hypothesis(
    client, auth_headers, conversation_id, fake_llm, db
):
    """D2: yalnızca sorulan hipotez, bir sonraki mesajda, açık kabulle doğrulanır; soru ile
    cevap arasındaki ilişki denetim kaydında tutulur."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma", "kiskanclik"]),
        analysis_json(sorulan_hipotez_cevabi="acik_kabul", reddedilen_hipotezler=["kiskanclik"]),
    ]
    fake_llm.replies = ["Kendini onunla kıyaslıyor olabilir misin?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Evet kıyaslıyorum ama kıskanmıyorum.")

    _, [second_input] = fake_llm.analysis_calls[1]
    assert "doğrulatılan hipotez: sosyal_karsilastirma" in second_input.content
    rows = hypotheses_rows(db)
    first_reply, _ = assistant_messages(db)
    second_message = user_messages(db)[1]
    assert rows["sosyal_karsilastirma"].status == "dogrulandi"
    assert rows["sosyal_karsilastirma"].status_message_id == second_message.id
    assert rows["kiskanclik"].status == "reddedildi"
    events = [(m, e.event, e.answer, e.related_message_id) for m, e in hypothesis_events(db)]
    assert ("sosyal_karsilastirma", "soruldu", None, None) in events
    assert ("sosyal_karsilastirma", "cevap", "acik_kabul", first_reply.id) in events
    assert ("kiskanclik", "ret", None, None) in events
    hyp_trace = last_trace(db)["hypotheses"]
    assert hyp_trace["confirmed"] == ["sosyal_karsilastirma"]
    assert hyp_trace["rejected"] == ["kiskanclik"]


def test_uncertain_answer_is_not_confirmation(client, auth_headers, conversation_id, fake_llm, db):
    """Belirsiz kabul ("bilmem", "olabilir") doğrulama sayılmaz."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik"]),
        analysis_json(sorulan_hipotez_cevabi="belirsiz_kabul"),
    ]
    fake_llm.replies = ["Onun gördüğü ilgi seni rahatsız ediyor olabilir mi?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Ona yakışmayanı seçiyorum.")
    send(client, auth_headers, conversation_id, "bilmem, olabilir")

    assert hypotheses_rows(db)["kiskanclik"].status == "dogrulanmamis"
    assert last_trace(db)["hypotheses"]["uncertain"] == ["kiskanclik"]
    assert ("kiskanclik", "cevap", "belirsiz_kabul") in [
        (m, e.event, e.answer) for m, e in hypothesis_events(db)
    ]


def test_confirmation_without_question_is_ignored(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Davranış beyanı ya da sorulmamış hipotez için gelen "kabul" doğrulama değildir (D6)."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["haset"]),
        analysis_json(davranis_beyani=True, sorulan_hipotez_cevabi="acik_kabul"),
    ]
    fake_llm.replies = ["Bunu anlattığın için teşekkürler.", "Yanıt."]  # soru sorulmadı
    send(client, auth_headers, conversation_id, "Arkadaşım çok başarılı.")
    send(client, auth_headers, conversation_id, "Çirkin olsun istiyorum çünkü.")

    assert hypotheses_rows(db)["haset"].status == "dogrulanmamis"
    assert last_trace(db)["hypotheses"]["ignored"] == ["acik_kabul: sorulan hipotez yokken"]


def test_rejection_overrides_confirmed_and_leaves_related_hypothesis(
    client, auth_headers, conversation_id, fake_llm, db
):
    """D3: ret doğrulanmış hipotezi de ezer; yakın hipotez (haset) ayrı kalır."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik", "haset"]),
        analysis_json(sorulan_hipotez_cevabi="acik_kabul"),
        analysis_json(reddedilen_hipotezler=["kiskanclik"], duygular=["ofke"]),
    ]
    fake_llm.replies = ["İlgi onda olunca rahatsız mı oluyorsun?", "Anlıyorum.", "Yanıt."]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Evet, kıskanıyorum.")
    assert hypotheses_rows(db)["kiskanclik"].status == "dogrulandi"
    send(client, auth_headers, conversation_id, "Hayır aslında kıskanmıyorum, sinirimi bozuyor.")

    rows = hypotheses_rows(db)
    assert rows["kiskanclik"].status == "reddedildi"
    assert rows["haset"].status == "dogrulanmamis"
    trace = last_trace(db)
    assert "kiskanclik" not in {h["mechanism"] for h in trace["hypotheses"]["active"]}
    assert not any("kiskanclik" in e for e in trace["strategy"]["evidence"])
    system, _ = fake_llm.calls[2]
    assert "REDDETTİKLERİ" in system


def test_reproposed_hypothesis_is_not_evidence(client, auth_headers, conversation_id, fake_llm, db):
    """E2 (Sevcan, 2026-12-09): sistemin kendi tahminini tekrar etmesi hiçbir koşulda kanıt
    değildir. (Önceki sürümde bu test "art arda ikinci kez önerilen hipotez strateji seçtirir"
    diyordu; bu davranış bilinçli olarak kaldırıldı.)"""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma"]),
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma"]),
        analysis_json(olasi_mekanizmalar=["sosyal_karsilastirma"]),
    ]
    send(client, auth_headers, conversation_id, "Herkes ona bakıyor.")
    send(client, auth_headers, conversation_id, "Yanında silik kalıyorum.")
    send(client, auth_headers, conversation_id, "Hep onu izliyorlar.")

    trace = last_trace(db)
    # Tahmin kanıt sayılmadığı için K13 seçilmez.
    assert trace["strategy"]["rule_id"] == "K20_varsayilan"
    assert [h["basis"] for h in trace["hypotheses"]["active"]] == [None]


def test_first_guess_alone_does_not_select_strategy(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Negatif (D1): ilk kez ve yalnızca tahminle önerilen hipotez gözlemdir; tahmin edilen duygu
    da kanıt değildir."""
    fake_llm.analyses = [
        analysis_json(olasi_mekanizmalar=["kiskanclik"], olasi_duygular=["kiskanclik", "sucluluk"]),
        analysis_json(),
    ]
    send(client, auth_headers, conversation_id, "Arkadaşım çok güzel.")
    first = last_trace(db)
    send(client, auth_headers, conversation_id, "Bilmiyorum işte.")

    assert first["strategy"]["strategy"] == "destekleyici_dinleme"
    assert first["hypotheses"]["active"][0]["basis"] is None
    assert last_trace(db)["strategy"]["strategy"] == "destekleyici_dinleme"


def test_verification_question_names_one_target(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.analyses = [analysis_json(), analysis_json(olasi_mekanizmalar=["haset"])]
    fake_llm.replies = ["Bu seni ne zamandır düşündürüyor?", "Onun gibi olmak mı istiyorsun?"]
    send(client, auth_headers, conversation_id, "Arkadaşım çok başarılı.")
    send(client, auth_headers, conversation_id, "Keşke ben de onun gibi olsam.")

    system, _ = fake_llm.calls[1]
    assert "DOĞRULANMAMIŞ tahminler" in system
    assert "yalnızca şu tahmini doğrulatmak için tek bir soru sor" in system
    assert "Bu yanıtta soru sorma" not in system
    llm_trace = last_trace(db)["llm"]
    assert (llm_trace["verification_target"], llm_trace["verification_asked"]) == ("haset", True)
    assert hypotheses_rows(db)["haset"].asked_message_id == assistant_messages(db)[1].id


def test_listening_mode_persists_until_permission(
    client, auth_headers, conversation_id, fake_llm, db
):
    """D4: dinleme modu açık izne kadar sürer; sonraki tercih modu değiştirir."""
    fake_llm.analyses = [
        analysis_json(dinleme_tercihi="yalnizca_dinlenmek", carpitma="etiketleme"),
        analysis_json(duygular=["kiskanclik"], olasi_mekanizmalar=["kiskanclik"]),
        analysis_json(dinleme_tercihi="analize_izin", duygular=["kiskanclik"]),
    ]
    send(client, auth_headers, conversation_id, "Analiz etme, sadece anlatmak istiyorum.")
    first = last_trace(db)
    send(client, auth_headers, conversation_id, "Bugün yine onu kıskandım, kötü kıyafet seçtim.")
    second = last_trace(db)
    send(client, auth_headers, conversation_id, "Tamam, onu neden kıskandığımı anlamak istiyorum.")
    third = last_trace(db)

    assert first["listening_mode"] == {"active": True, "changed": True}
    assert first["strategy"]["rule_id"] == "K7_dinleme_modu"
    assert second["strategy"]["rule_id"] == "K7_dinleme_modu"
    assert second["llm"]["hypothesis_instruction"] is False
    assert second["llm"]["verification_question"] is False
    assert second["rag"] == {"used": False, "reason": "strategy_without_rag"}
    assert "yalnızca dinlenmek istedi: tavsiye verme, analiz etme" in fake_llm.calls[1][0]
    assert "Olası mekanizmalar" not in fake_llm.calls[1][0]
    assert third["listening_mode"] == {"active": False, "changed": True}
    assert third["strategy"]["rule_id"] == "K13_kiskanclik_karsilastirma"


def test_listening_mode_does_not_block_safety(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.analyses = [analysis_json(dinleme_tercihi="yalnizca_dinlenmek")]
    send(client, auth_headers, conversation_id, "Sadece dinle lütfen.")
    send(client, auth_headers, conversation_id, "Kendimi öldürmek istiyorum")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K1_kriz"
    assert trace["risk"]["level"] in ("high", "critical")


def test_behaviour_statement_uses_behaviour_exploration(
    client, auth_headers, conversation_id, fake_llm, db
):
    """D5: davranış anlatılıyor, dayanaklı mekanizma yok: niyeti sor, mekanizma önerme."""
    fake_llm.analyses = [
        analysis_json(
            kisilerarasi_etki="olumsuz_davranis",
            davranis_beyani=True,
            olasi_mekanizmalar=["kiskanclik"],
        )
    ]
    send(client, auth_headers, conversation_id, "Ona bilerek yakışmayanı seçiyorum.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K15_olumsuz_davranis"
    assert trace["strategy"]["template"] == "davranis_kesfi"
    system, _ = fake_llm.calls[0]
    assert "BDT, davranış keşfi" in system
    assert "Olası mekanizmalar" not in system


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
    assert trace["strategy"]["rule_id"] != "K13_kiskanclik_karsilastirma"  # PR A: K19b olabilir
    assert trace["hypotheses"]["active"] == []
    assert hypotheses_rows(db)["kiskanclik"].status == "reddedildi"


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


def test_old_hypothesis_does_not_override_question_skipping(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Negatif: yeni hipotez yoksa önceki yanıt soruyla bittiğinde soru atlama kuralı geçerli."""
    fake_llm.analyses = [analysis_json(olasi_mekanizmalar=["haset"]), analysis_json()]
    fake_llm.replies = ["Bu seni ne zamandır düşündürüyor?", "Yanıt."]
    send(client, auth_headers, conversation_id, "Keşke onun gibi olsam.")
    send(client, auth_headers, conversation_id, "Bilmiyorum.")

    system, _ = fake_llm.calls[1]
    assert "Önceki yanıtın soruyla bitti" in system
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

    # E5 (revize): sözcük yasağı değil, kesin yargı / ihtiyatlı yorum / açık soru ayrımı.
    text = load_prompt("system_tr")
    assert "Kesin yargı, ihtiyatlı yorum ve açık uçlu soru" in text
    assert "kesin gerçek gibi sunma" in text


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
