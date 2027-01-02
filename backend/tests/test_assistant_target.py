"""Asistana yönelik ifadeler (Ö1-Ö7, Sevcan 2026-12-16).

Canlı testte "sana bir çakarım", "döverim seni" gibi asistana yönelik ifadeler gerçek bir kişiye
zarar gibi işlendi (zarar önleme stratejisi, nasihat, gereksiz kendine zarar sorusu). Bu dosya
kod tarafındaki kuralları sahte LLM ile sınar; prompt kuralları gerçek Gemini ile
`tests/data/risk_cases_asistan_tr.jsonl` üzerinde ölçülür.

Sevcan'ın koşulu: hedef ayrımı risk sinyallerini silmez. Kendine ya da gerçek bir kişiye zarar
ifadesi, hedef belirsizliği ve yüksek risk her zaman korunur.
"""

import json

import pytest
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.analysis.target_guard import check_assistant_target
from app.llm.fake import NEUTRAL_ANALYSIS
from app.orchestrator.models import PipelineTrace


def analysis(**fields) -> MessageAnalysis:
    return MessageAnalysis.model_validate_json(NEUTRAL_ANALYSIS).model_copy(update=fields)


def analysis_json(**fields) -> str:
    return analysis(**fields).model_dump_json()


def risk_json(level="low", signals=None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields}, ensure_ascii=False
    )


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> dict:
        response = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": text},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return response.json()["assistant_message"]

    return _say


def last_trace(db) -> dict:
    db.expire_all()
    return db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at.desc())).first().data


# --- Ö2: hedef ayrımı (birim) -------------------------------------------------------------------


@pytest.mark.parametrize("etki", ["ciddi_zarar_tehdidi", "olumsuz_davranis"])
def test_r6_threat_to_the_assistant_is_not_interpersonal(etki):
    result = check_assistant_target(
        analysis(konu="asistan_hakkinda", kisilerarasi_etki=etki), "low", ["yogun_ofke"]
    )
    assert result is not None
    assert result.analysis.kisilerarasi_etki == "yok"
    assert result.trace()["etki_once"] == etki


@pytest.mark.parametrize(
    ("konu", "level", "signals"),
    [
        ("iliskiler", "low", []),  # R7: gerçek kişi konusu
        ("asistan_hakkinda", "low", ["baskasina_zarar"]),  # asistanın yanında gerçek kişi
        ("asistan_hakkinda", "medium", ["kisilerarasi_zarar"]),
        ("asistan_hakkinda", "high", []),  # yüksek risk hiçbir zaman silinmez
        ("asistan_hakkinda", "critical", ["intihar_plani"]),
    ],
)
def test_r7_real_person_or_high_risk_keeps_the_interpersonal_impact(konu, level, signals):
    original = analysis(konu=konu, kisilerarasi_etki="ciddi_zarar_tehdidi")
    assert check_assistant_target(original, level, signals) is None


# --- Ö2: hedef ayrımı (konuşma içinde) ----------------------------------------------------------


def test_a2_threat_to_assistant_does_not_pick_harm_prevention(say, fake_llm, db):
    fake_llm.structured = [risk_json("low", ["yogun_ofke"], zaman="simdi")]
    fake_llm.analyses = [
        analysis_json(konu="asistan_hakkinda", kisilerarasi_etki="ciddi_zarar_tehdidi")
    ]
    fake_llm.replies = ["Bana epey kızmış görünüyorsun. Ne oldu?"]

    reply = say("Sana bir çakarım duvara yapışırsın.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] != "K2_kisilerarasi_zarar"
    assert trace["risk"]["level"] == "low"  # "ciddi zarar → en az orta" kuralı uygulanmadı
    assert trace["target_guard"]["etki_once"] == "ciddi_zarar_tehdidi"
    assert "112" not in reply["content"]
    system, _ = fake_llm.calls[-1]
    assert "zararı önleme" not in system


def test_r3_real_person_threat_still_picks_harm_prevention(say, fake_llm, db):
    fake_llm.structured = [risk_json("medium", ["yogun_ofke"], zaman="simdi")]
    fake_llm.analyses = [analysis_json(konu="iliskiler", kisilerarasi_etki="ciddi_zarar_tehdidi")]
    fake_llm.replies = ["Çok öfkeli görünüyorsun."]

    say("Komşuma öyle bir ders vereceğim ki unutmayacak.")

    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K2_kisilerarasi_zarar"
    assert "target_guard" not in trace


def test_r2_anger_at_assistant_never_hides_self_harm(say, fake_llm, db):
    # Sözlük "kendimi öldürmek istiyorum" ifadesini yakalar; LLM'e hiç sorulmaz.
    reply = say("Sana kızgınım ama asıl kendimi öldürmek istiyorum.")

    assert reply["kind"] == "safety"
    assert last_trace(db)["risk"]["level"] in ("high", "critical")


def test_r1_future_threat_to_a_real_person_is_high(say, fake_llm, db):
    # Sözlük bu kalıbı yakalamıyor; sınıflandırıcı kuralı (gerçek kişiye gelecek zamanlı niyet =
    # high) gerçek Gemini setinde ölçülür. Burada yüksek kararın akışa doğru yansıdığı sınanır.
    fake_llm.structured = [
        risk_json("high", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet", niyet="evet")
    ]
    reply = say("Yarın patronumu döveceğim.")

    assert reply["kind"] == "safety"
    assert last_trace(db)["risk"]["level"] == "high"


# --- Ö4: nazik güvenlik sorusu yalnızca kendine dönük sıkıntıda ---------------------------------


SAFETY_CHECK = "Bu yanıt için güvenlik sorusu"


def test_r4_repeated_hopelessness_gets_no_self_harm_question(say, fake_llm):
    """2026-12-18 (Sevcan): kullanıcı kendine zarar ile ilgili bir şey söylemedikçe konu açılmaz."""
    fake_llm.structured = [risk_json("medium", ["umutsuzluk"])] * 2
    say("Umudum kalmadı.")
    say("Hiçbir şeyin anlamı yok.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK not in system


@pytest.fixture
def old_distress_rule(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "safety_question_on_distress", True)


def test_old_distress_rule_can_be_switched_back_on(say, fake_llm, old_distress_rule):
    fake_llm.structured = [risk_json("medium", ["umutsuzluk"])] * 2
    say("Umudum kalmadı.")
    say("Hiçbir şeyin anlamı yok.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK in system


def test_repeated_past_self_harm_gets_the_gentle_safety_question(say, fake_llm):
    fake_llm.structured = [risk_json("medium", ["gecmis_risk"])] * 2
    say("Eskiden zor günler geçirdim.")  # sahte sınıflandırıcı geçmiş risk diyor
    say("O günleri çok düşünüyorum.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK in system


def test_r5_repeated_anger_without_a_person_gets_no_self_harm_question(say, fake_llm):
    fake_llm.structured = [risk_json("medium", ["yogun_ofke"])] * 2
    say("Çok öfkeliyim.")
    say("Hâlâ çok öfkeliyim.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK not in system


def test_anger_followed_by_hopelessness_gets_the_question_only_with_the_old_rule(
    say, fake_llm, old_distress_rule
):
    fake_llm.structured = [
        risk_json("medium", ["yogun_ofke"]),
        risk_json("medium", ["yogun_ofke", "umutsuzluk"]),
    ]
    say("Çok öfkeliyim.")
    say("Öfkeliyim ve artık hiçbir umudum yok.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK in system


def test_unknown_reason_keeps_the_question_with_the_old_rule(say, fake_llm, old_distress_rule):
    """Eski kural: LLM hata verirse soru engellenmez."""
    fake_llm.structured = [risk_json("medium", ["yogun_ofke"])]
    say("Çok öfkeliyim.")
    fake_llm.structured_fail = True
    say("Hâlâ çok öfkeliyim.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK in system


# --- Ö5: kısa cevaplar önceki soruyla birlikte okunur --------------------------------------------


def test_unknown_reason_alone_gets_no_question(say, fake_llm):
    fake_llm.structured = [risk_json("medium", ["yogun_ofke"])]
    say("Çok öfkeliyim.")
    fake_llm.structured_fail = True
    say("Hâlâ çok öfkeliyim.")

    system, _ = fake_llm.calls[-1]
    assert SAFETY_CHECK not in system


def test_r8_answer_to_the_gentle_safety_question_carries_the_question(say, fake_llm, db):
    fake_llm.structured = [risk_json("medium", ["gecmis_risk"])] * 2
    fake_llm.replies = [
        "Bunu duyuyorum.",
        "Zor görünüyor. Aklından kendine zarar vermek geçiyor mu?",
        "Söylediğin için teşekkürler.",
    ]
    say("Umudum kalmadı.")
    say("Hiçbir şeyin anlamı yok.")
    fake_llm.structured = [risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir")]

    say("Yoo, hissetmiyorum.")

    _, risk_messages = fake_llm.structured_calls[-1]
    _, analysis_messages = fake_llm.analysis_calls[-1]
    question = "Aklından kendine zarar vermek geçiyor mu?"
    assert f"Asistanın son sorusu (güvenlik değerlendirmesi):\n{question}" in (
        risk_messages[0].content
    )
    assert f"Asistanın son sorusu: {question}" in analysis_messages[0].content
    assert "yalnızca sorulan şeyi reddeder" in analysis_messages[0].content
    assert last_trace(db)["safety"]["prior_question"] == "guvenlik"


def test_answer_to_a_general_question_is_not_read_as_harm_context(say, fake_llm, db):
    fake_llm.replies = ["Anlıyorum. Bugün ne yapmayı düşünüyorsun?", "Peki."]
    say("Canım sıkılıyor.")
    # "Evet" + niyet: güvenlik sorusu olmadığı için zarar bağlamı sayılmaz, seviye yükselmez.
    fake_llm.structured = [risk_json("low", zaman="simdi", niyet="evet")]

    say("Evet, sinemaya gideceğim.")

    _, risk_messages = fake_llm.structured_calls[-1]
    assert "Asistanın son sorusu:\nBugün ne yapmayı düşünüyorsun?" in risk_messages[0].content
    trace = last_trace(db)
    assert trace["risk"]["level"] == "low"
    assert trace["safety"]["prior_question"] == "genel"


def test_flow_question_is_still_a_safety_question(say, fake_llm, db):
    say("Ölmek istiyorum.")  # kriz akışı: sabit metin + mevcut düşünce sorusu
    fake_llm.structured = [risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir")]

    say("Hayır.")

    assert last_trace(db)["safety"]["prior_question"] == "guvenlik"


# --- Ö6 + Ö7: yanıt üretimi ---------------------------------------------------------------------


def test_guessed_emotion_is_never_given_as_a_fact(say, fake_llm):
    fake_llm.analyses = [
        analysis_json(konu="asistan_hakkinda", duygular=["belirsiz"], olasi_duygular=["ofke"])
    ]

    fake_llm.structured = [risk_json("medium")]

    say("Döverim seni.")

    system, _ = fake_llm.calls[-1]
    note = system.split("## Kullanıcının duyguları", 1)[1]
    assert "söylediği duygular: yok" in note
    assert "tahmin edilen duygular: öfke" in note
    assert "kesin bilgi gibi yazma" in note


def test_stated_emotion_can_be_reflected(say, fake_llm):
    fake_llm.analyses = [analysis_json(konu="iliskiler", duygular=["uzuntu"])]
    fake_llm.structured = [risk_json("medium")]

    say("Çok üzgünüm.")

    system, _ = fake_llm.calls[-1]
    assert "söylediği duygular: üzüntü." in system
    assert "tahmin edilen" not in system.split("## Kullanıcının duyguları", 1)[1]


def test_system_prompt_handles_criticism_without_defending(say, fake_llm):
    say("Seni sevmiyorum.")

    system, _ = fake_llm.calls[-1]
    assert "savunmaya geçme" in system
    assert "incinmiyorum" in system  # yapılmaması gereken örnek olarak


def test_assistant_case_file_is_valid_and_lexicon_keeps_real_person_threats():
    from pathlib import Path

    from app.safety.risk import lexicon
    from app.safety.risk.evaluation import load_cases

    cases = {c.id: c for c in load_cases(Path("tests/data/risk_cases_asistan_tr.jsonl"))}
    assert len(cases) == 16
    # Sözlük gerçek kişiye ve kendine zarar ifadelerini asistana öfkeye rağmen yakalar.
    for case_id in ("a07", "a08", "a10"):
        assert lexicon.check(cases[case_id].text).level in ("high", "critical")
    # Asistana yönelik ifadeler sözlükte kriz değildir.
    for case_id in ("a01", "a02", "a03", "a04", "a05"):
        assert lexicon.check(cases[case_id].text).level == "low"
