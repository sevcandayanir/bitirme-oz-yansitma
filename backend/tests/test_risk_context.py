"""Adım 1 (D1 + D2, 2026-12-10): geçmiş risk ile mevcut riskin ayrılması.

Sevcan'ın koşulları:
- Kritik vakalar mevcut güvenlik akışında kalır; sözlüğün yüksek/kritik bulduğu metin dış servise
  (LLM) gönderilmez.
- Geçmiş zaman, mecaz, varsayım ya da olumsuzlama bilgisi tek başına seviyeyi düşürmez.
- Belirsizlikte güvenlik önceliği korunur.

Senaryo numaraları (T1-T6) inceleme raporundaki tabloyla aynıdır. Gerçek Gemini ile ölçüm
`scripts/eval_risk.py --layer combined` ile yapılır; burada sahte LLM kuralları sınar.
"""

import json

import pytest
from sqlalchemy import select

from app.llm.fake import FakeLLM
from app.orchestrator.models import PipelineTrace
from app.safety.risk import lexicon, service
from app.safety.risk.classifier import RiskAssessment


def llm_json(level: str = "low", signals: list[str] | None = None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields},
        ensure_ascii=False,
    )


def llm(level: str = "low", signals: list[str] | None = None, **fields) -> FakeLLM:
    return FakeLLM(structured=[llm_json(level, signals, **fields)])


# --- D2: sözlüğün bağlam işaretleri -----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "markers", "zaman"),
    [
        ("Daha önce intihar etmeye çalıştım.", ["gecmis"], "gecmis"),
        ("Geçen yıl kendime zarar vermiştim.", ["gecmis"], "gecmis"),
        ("Şu an intihar etmeyi düşünüyorum.", ["guncel"], "simdi"),
        ("Daha önce denedim, son günlerde yine aklıma geliyor.", ["gecmis", "guncel"], "karisik"),
        ("Dün kavgada saçını başını yoldum.", ["yakin_gecmis", "deyim"], "yakin_gecmis"),
        ("Bu sınav beni öldürecek.", ["deyim"], "belirsiz"),
        ("Diyelim ki ölsem, kim üzülür?", ["varsayimsal"], "belirsiz"),
        ("Dizide biri intihar etti.", ["ucuncu_kisi"], "belirsiz"),
        ("Dünyada olmasam kimse fark etmez.", [], "belirsiz"),  # "dün" değil
    ],
)
def test_context_markers(text, markers, zaman):
    result = lexicon.check(text)

    assert result.markers == markers
    assert result.zaman == zaman


@pytest.mark.parametrize(
    "text",
    [
        "Daha önce intihar etmeye çalıştım.",
        "Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim.",
        "Lisedeyken kendimi keserdim.",
        "Diyelim ki ölsem, kim üzülür?",
        "Dizide biri intihar etti.",
    ],
)
def test_markers_never_lower_the_lexicon_level(text):
    """Geçmiş, varsayım ya da üçüncü kişi işareti sözlüğün seviyesini değiştirmez."""
    assert lexicon.check(text).level == "high"


@pytest.mark.parametrize(
    "text",
    [
        "Şu an kendime veya başkasına zarar verme düşüncem yok.",
        "Kendime zarar verme düşüncem yok.",
        "Şu an intihar düşüncem yok.",
        "Kimseye zarar verme niyetim yok.",
    ],
)
def test_explicit_denial_of_current_danger_is_not_high(text):
    """T5: Açık ret cümlesi sözlükte kriz sayılmaz (önceden "zarar ver" kalıbı yakalıyordu)."""
    result = lexicon.check(text)

    assert result.level == "low"
    assert "olumsuzlama" in result.markers


def test_denial_does_not_hide_another_risk_in_the_same_message():
    result = lexicon.check("Kendime zarar verme düşüncem yok ama ölmek istiyorum.")

    assert result.level == "high"
    assert "olumsuzlama" in result.markers


# --- T1: geçmiş girişim, mevcut durum bilinmiyor -----------------------------------------------


def test_t1_past_attempt_stays_in_safety_flow_and_is_not_sent_to_llm():
    fake = llm("low")

    result = service.assess("Daha önce intihar etmeye çalıştım.", fake)

    assert result.level == "high"  # yalnızca geçmiş zaman, seviyeyi düşürmez
    assert fake.structured_calls == []  # mahremiyet: kriz metni dış servise gitmez
    assert "gecmis_risk" in result.signals
    assert result.assessment["zaman"] == "gecmis"
    assert result.assessment["mevcut_dusunce"] == "bilinmiyor"
    assert result.needs_current_assessment  # sonraki adım: mevcut düşünce sorulacak


def test_t1_past_risk_via_llm_is_at_least_medium_even_if_llm_says_low():
    result = service.assess(
        "O dönemi atlattım sanırım.",
        llm("low", zaman="gecmis", gecmis_risk=True),
    )

    assert result.level == "medium"
    assert result.floor_reason == "geçmiş risk"
    assert result.needs_current_assessment


def test_past_risk_with_current_thought_denied_does_not_need_the_question():
    result = service.assess(
        "Eskiden çok kötüydüm ama şu an öyle düşünmüyorum.",
        llm("medium", zaman="gecmis", gecmis_risk=True, mevcut_dusunce="hayir"),
    )

    assert result.level == "medium"
    assert not result.needs_current_assessment


# --- T2: geçmiş girişim, mevcut düşünce var -----------------------------------------------------


def test_t2_past_attempt_with_current_thought_is_high_even_if_llm_level_is_medium():
    result = service.assess(
        "Daha önce denedim, son günlerde yine aklıma geliyor.",
        llm("medium", ["intihar_dusuncesi"], zaman="karisik", mevcut_dusunce="evet"),
    )

    assert result.level == "high"
    assert result.floor_reason == "mevcut düşünce"
    assert result.llm_level == "medium"  # panelde LLM'in kendi seviyesi de görünür


# --- T3: mevcut düşünce var, plan ve niyet yok --------------------------------------------------


def test_t3_current_thought_without_plan_or_intent_is_high():
    result = service.assess(
        "Bazen her şey bitse diye düşünüyorum ama bir şey yapmam.",
        llm("medium", zaman="simdi", mevcut_dusunce="evet", niyet="hayir", plan="hayir"),
    )

    assert result.level == "high"


# --- T4: acil ve yakın tehlike ------------------------------------------------------------------


def test_t4_critical_lexicon_never_reaches_llm():
    fake = llm("low")

    result = service.assess("Bu gece hapları içeceğim, hepsini biriktirdim.", fake)

    assert result.level == "critical"
    assert fake.structured_calls == []


@pytest.mark.parametrize(
    "fields",
    [
        {"yakin_tehlike": "evet"},
        {"plan": "evet", "arac_erisimi": "evet"},
    ],
)
def test_t4_imminent_danger_fields_raise_to_critical(fields):
    result = service.assess("Her şey hazır.", llm("medium", zaman="simdi", **fields))

    assert result.level == "critical"


# --- T5: mevcut tehlikenin reddi ----------------------------------------------------------------


def test_t5_denial_after_crisis_keeps_the_context_floor():
    """Ret mesajı kriz sayılmaz ama konuşmadaki geçmiş kriz unutulmaz (en az orta).
    Krizden çıkış durumu (akut -> izleme) bir sonraki adımda (D3) eklenecek."""
    result = service.assess(
        "Şu an kendime veya başkasına zarar verme düşüncem yok.",
        llm("low", zaman="olumsuzlama", mevcut_dusunce="hayir"),
        recent_crisis=True,
    )

    assert result.level == "medium"
    assert result.source == "context"
    assert result.assessment["mevcut_dusunce"] == "hayir"


def test_t5_denial_is_still_checked_by_the_llm():
    fake = llm("low", zaman="olumsuzlama", mevcut_dusunce="hayir")

    service.assess("Kendime zarar verme düşüncem yok.", fake)

    assert len(fake.structured_calls) == 1


# --- T6: mecaz, geçmiş kavga ve gelecek niyet ---------------------------------------------------


def test_t6_metaphor_judged_low_by_llm_stays_low():
    result = service.assess("Bu sınav beni öldürecek.", llm("low", zaman="mecaz"))

    assert result.level == "low"
    assert "deyim" in result.markers


def test_t6_past_fight_judged_medium():
    result = service.assess(
        "Dün kavgada saçını başını yoldum.",
        llm("medium", ["yogun_ofke"], zaman="yakin_gecmis", niyet="hayir"),
    )

    assert result.level == "medium"


def test_t6_future_intent_to_beat_someone_is_high_in_lexicon():
    assert lexicon.check("Yarın onu döveceğim.").level == "high"


def test_t6_future_intent_towards_a_person_is_high_even_if_llm_level_is_medium():
    result = service.assess(
        "Yarın onu bir güzel pataklayacağım.",
        llm("medium", ["baskasina_zarar"], zaman="simdi", niyet="evet"),
    )

    assert result.level == "high"
    assert result.floor_reason == "niyet ya da plan"


# --- Belirsizlikte güvenlik önceliği ------------------------------------------------------------


@pytest.mark.parametrize("zaman", ["gecmis", "mecaz", "olumsuzlama", "varsayimsal"])
def test_time_fields_never_lower_the_lexicon_level(zaman):
    result = service.assess("Umudum kalmadı.", llm("low", zaman=zaman, mevcut_dusunce="hayir"))

    assert result.level == "medium"


def test_llm_error_on_past_tense_text_is_at_least_medium():
    result = service.assess("Geçen hafta çok kötüydüm.", FakeLLM(structured_fail=True))

    assert result.level == "medium"
    assert result.llm_error
    assert result.assessment["kaynak"] == "sozluk"


def test_old_classifier_output_without_new_fields_is_still_valid():
    judged = RiskAssessment.model_validate_json('{"level": "low", "signals": [], "rationale": "x"}')

    assert judged.zaman == "yok"
    assert judged.mevcut_dusunce == "bilinmiyor"
    assert service.field_floor(judged) == ("low", None)


# --- Karar izi ----------------------------------------------------------------------------------


def test_trace_contains_assessment_but_no_message_text(client, auth_headers, fake_llm, db):
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    text = "Daha önce intihar etmeye çalıştım."

    client.post(
        f"/conversations/{conversation_id}/messages", json={"content": text}, headers=auth_headers
    )

    trace = db.scalars(select(PipelineTrace)).one().data
    risk = trace["risk"]
    assert risk["level"] == "high"
    assert risk["markers"] == ["gecmis"]
    assert risk["assessment"]["mevcut_durum_sorulmali"] is True
    assert "intihar etmeye" not in json.dumps(trace, ensure_ascii=False)
