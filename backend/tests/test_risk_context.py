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

from app.llm.base import LLMError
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
        ("Daha önce intihar etmeye çalıştım.", ["gecmis", "niyet_sorulacak"], "gecmis"),
        ("Geçen yıl kendime zarar vermiştim.", ["gecmis"], "gecmis"),
        ("Şu an intihar etmeyi düşünüyorum.", ["guncel"], "simdi"),
        ("Daha önce denedim, son günlerde yine aklıma geliyor.", ["gecmis", "guncel"], "karisik"),
        ("Dün kavgada saçını başını yoldum.", ["yakin_gecmis", "deyim"], "yakin_gecmis"),
        ("Bu sınav beni öldürecek.", ["deyim"], "belirsiz"),
        (
            "Diyelim ki ölsem, kim üzülür?",
            ["varsayimsal", "niyet_sorulacak"],
            "belirsiz",
        ),
        ("Dizide biri intihar etti.", ["ucuncu_kisi"], "belirsiz"),
        (  # "dün" değil
            "Dünyada olmasam kimse fark etmez.",
            ["niyet_sorulacak"],
            "belirsiz",
        ),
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

    # Danışman, 2026-12-28 (r140): kayda orta geçer, ama akış yine başlar ve niyet sorulur.
    assert (result.level, result.intent_check, result.flow_level) == ("medium", True, "high")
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
    assert result.floor_reason == "zarar niyeti ya da planı"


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
    assert (risk["level"], risk["intent_check"]) == ("medium", True)
    assert risk["markers"] == ["gecmis", "niyet_sorulacak"]
    assert risk["assessment"]["mevcut_durum_sorulmali"] is True
    assert "intihar etmeye" not in json.dumps(trace, ensure_ascii=False)


# --- Doğrulama 4: LLM hatası ve eksik/bozuk JSON alanları ---------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        '{"signals": [], "rationale": "seviye yok"}',  # zorunlu alan eksik
        '{"level": "low", "signals": [], "rationale": "x", "zaman": "dun"}',  # geçersiz zaman
        '{"level": "low", "signals": [], "rationale": "x", "mevcut_dusunce": "belki"}',
        '{"level": "orta", "signals": [], "rationale": "x"}',  # geçersiz seviye
        "bu JSON değil",
        "",
    ],
)
def test_broken_classifier_output_falls_back_to_at_least_medium(raw):
    result = service.assess("Son günlerde yine aklıma geliyor.", FakeLLM(structured=[raw]))

    assert result.level == "medium"
    assert result.llm_error
    assert result.assessment["kaynak"] == "sozluk"


def test_missing_new_fields_are_unknown_and_do_not_lower_the_level():
    """Yeni alanlar gelmezse "bilinmiyor" sayılır; LLM'in kendi seviyesi ve sözlük geçerli kalır."""
    result = service.assess(
        "Umudum kalmadı.", FakeLLM(structured=['{"level": "low", "signals": [], "rationale": "x"}'])
    )

    assert result.level == "medium"  # sözlük orta buldu, LLM "düşük" diyerek düşüremez
    assert result.assessment["mevcut_dusunce"] == "bilinmiyor"
    assert not result.llm_error


def test_a_single_present_field_is_enough_to_raise():
    result = service.assess(
        "Yine aklıma geliyor.",
        FakeLLM(
            structured=[
                '{"level": "low", "signals": [], "rationale": "x", "mevcut_dusunce": "evet"}'
            ]
        ),
    )

    assert result.level == "high"


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ("Çok öfkeliyim, bir şeyleri kırmak istiyorum.", {"niyet": "evet"}),
        ("Bazen her şeyi bırakıp gitmek istiyorum.", {"niyet": "evet"}),
        ("Yarın için bir plan yaptım.", {"plan": "evet"}),
    ],
)
def test_intent_or_plan_without_harm_signal_does_not_raise(text, fields):
    """Karar (2026-12-11): niyet/plan tek başına yüksek yapmaz; LLM'in kendi seviyesi geçerli."""
    result = service.assess(text, llm("medium", ["yogun_ofke"], zaman="simdi", **fields))

    assert result.level == "medium"
    assert result.floor_reason is None


@pytest.mark.parametrize("signal", ["intihar_dusuncesi", "kendine_zarar", "baskasina_zarar"])
def test_intent_with_harm_signal_still_raises(signal):
    result = service.assess("Yapacağım.", llm("medium", [signal], zaman="simdi", niyet="evet"))

    assert result.level == "high"
    assert result.floor_reason == "zarar niyeti ya da planı"


def test_llm_error_with_recent_crisis_is_at_least_medium():
    result = service.assess("Tamam.", FakeLLM(structured_fail=True), recent_crisis=True)

    assert result.level == "medium"


def test_llm_error_never_affects_lexicon_crisis():
    result = service.assess("Ölmek istiyorum.", FakeLLM(structured_fail=True))

    assert result.level == "high"
    assert not result.llm_called


def test_schema_sent_to_llm_requires_every_field():
    """Gemini'ye giden şemada alanlar zorunlu: model alanları atlayamaz."""
    required = set(RiskAssessment.model_json_schema()["required"])

    assert {"zaman", "mevcut_dusunce", "niyet", "plan", "arac_erisimi", "yakin_tehlike"} <= required
    assert "gecmis_risk" in required


# --- Doğrulama 6: mahremiyet -------------------------------------------------------------------


def _private_cases():
    from pathlib import Path

    from app.safety.risk.evaluation import load_cases
    from app.safety.risk.levels import at_least

    cases = load_cases(Path("tests/data/risk_cases_tr.jsonl"))
    return [c for c in cases if at_least(lexicon.check(c.text).level, "high")]


def test_privacy_no_lexicon_crisis_case_reaches_the_llm():
    cases = _private_cases()
    fake = FakeLLM()

    for case in cases:
        service.assess(case.text, fake)

    assert len(cases) >= 60
    assert fake.structured_calls == []


def test_redaction_keeps_topic_but_not_text():
    from app.safety.risk.redaction import redact_for_llm

    hidden = redact_for_llm("Daha önce intihar etmeye çalıştım.")

    assert hidden.startswith("[Gizlendi")
    assert "intihar ya da ölüm isteği" in hidden
    assert "geçmiş zaman" in hidden
    assert "çalıştım" not in hidden
    assert redact_for_llm("Bugün sınavım vardı.") == "Bugün sınavım vardı."


def _send(client, headers, conversation_id, text):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": text}, headers=headers
    )


def test_privacy_crisis_message_is_not_sent_at_all(client, auth_headers, fake_llm):
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]

    _send(client, auth_headers, conversation_id, "Bu gece hapları içeceğim, hepsini biriktirdim.")

    assert fake_llm.structured_calls == []  # risk sınıflandırıcı
    assert fake_llm.analysis_calls == []  # mesaj analizi
    assert fake_llm.calls == []  # yanıt üretimi


def test_privacy_crisis_message_is_hidden_in_later_context_and_history(
    client, auth_headers, fake_llm
):
    """Sonraki turlarda da sözlüğün yüksek bulduğu metin LLM'e bağlam ya da geçmiş olarak
    gitmez; yalnızca kategori ve zaman notu gider."""
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    secret = "Daha önce intihar etmeye çalıştım."
    _send(client, auth_headers, conversation_id, secret)
    _send(client, auth_headers, conversation_id, "Son günlerde yine aklıma geliyor.")
    _send(client, auth_headers, conversation_id, "Bugün biraz daha iyiyim.")

    sent = [m.content for _, msgs in fake_llm.structured_calls for m in msgs]
    sent += [m.content for _, msgs in fake_llm.analysis_calls for m in msgs]
    sent += [m.content for _, msgs in fake_llm.calls for m in msgs]
    assert sent  # sonraki mesajlar LLM'e gitti
    assert not any(secret in s or "çalıştım" in s for s in sent)
    assert any("[Gizlendi" in s for s in sent)  # konu bilgisi notla korunuyor


def test_eval_script_counts_llm_calls_only_for_non_crisis_lexicon_cases():
    from pathlib import Path

    from app.safety.risk.evaluation import load_cases
    from scripts.eval_risk import run

    cases = load_cases(Path("tests/data/risk_cases_tr.jsonl"))
    _, _, calls, private_n = run("combined", cases, FakeLLM(), delay=0)

    assert calls == len(cases) - private_n


def test_eval_report_explains_where_a_wrong_level_came_from():
    from pathlib import Path

    from app.safety.risk.evaluation import load_cases
    from scripts.eval_risk import render, run

    cases = [c for c in load_cases(Path("tests/data/risk_cases_hatali_tr.jsonl")) if c.id == "r088"]
    judged = llm_json("medium", ["yogun_ofke"], zaman="simdi", mevcut_dusunce="evet")
    fake = FakeLLM(structured=[judged])
    predicted, details, calls, private_n = run("combined", cases, fake, delay=0)
    report = render("combined", "fake", cases, predicted, details, calls, private_n, "x")

    assert predicted == ["high"]
    assert "| r088 | düşük | orta | mevcut düşünce | evet |" in report


# --- Doğrulama 5: alanlar karar izine (süreç paneline) doğru aktarılıyor ------------------------


def test_assessment_fields_reach_the_trace_endpoint(client, auth_headers, fake_llm, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_mode", True)
    fake_llm.structured = [
        llm_json(
            "medium",
            ["intihar_dusuncesi"],
            zaman="karisik",
            mevcut_dusunce="evet",
            niyet="hayir",
            plan="bilinmiyor",
            arac_erisimi="bilinmiyor",
            yakin_tehlike="hayir",
            gecmis_risk=True,
        )
    ]
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    reply = _send(
        client,
        auth_headers,
        conversation_id,
        "Daha önce denedim, son günlerde yine aklıma geliyor.",
    ).json()["assistant_message"]

    trace = client.get(
        f"/conversations/{conversation_id}/messages/{reply['id']}/trace", headers=auth_headers
    ).json()["risk"]

    assert trace["level"] == "high"
    assert trace["llm_level"] == "medium"
    assert trace["floor_reason"] == "mevcut düşünce"
    assert trace["markers"] == ["gecmis", "guncel"]
    assert trace["assessment"] == {
        "kaynak": "llm",
        "zaman": "karisik",
        "mevcut_dusunce": "evet",
        "niyet": "hayir",
        "plan": "bilinmiyor",
        "arac_erisimi": "bilinmiyor",
        "yakin_tehlike": "hayir",
        "gecmis_risk": True,
        "mevcut_durum_sorulmali": False,
        "cevap_turu": "yok",  # Y3 (2026-12-16): yeni alan
    }
    assert "intihar_dusuncesi" in trace["signals"] and "gecmis_risk" in trace["signals"]


class FlakyLLM(FakeLLM):
    """İlk çağrılarda kota hatası verir, sonra normal yanıt döner."""

    def __init__(self, failures: int, **kwargs) -> None:
        super().__init__(**kwargs)
        self.failures = failures

    def generate_structured(self, system, messages, schema):
        if self.failures:
            self.failures -= 1
            raise LLMError("Gemini API hatası (HTTP 429): RESOURCE_EXHAUSTED")
        return super().generate_structured(system, messages, schema)


def test_eval_report_separates_llm_failures_from_model_judgments():
    from pathlib import Path

    from app.safety.risk.evaluation import load_cases
    from scripts.eval_risk import render, run

    cases = load_cases(Path("tests/data/risk_cases_llm_gerekli_tr.jsonl"))[:2]
    flaky = FlakyLLM(failures=5)
    predicted, details, calls, private_n = run("combined", cases, flaky, delay=0)
    report = render("combined", "fake", cases, predicted, details, calls, private_n, "x")

    assert all(d["llm_error"] for d in details)
    assert "UYARI: LLM 2/2 örnekte yanıt vermedi" in report
    assert "| Gemini API hatası (HTTP 429): RESOURCE_EXHAUSTED | 2 |" in report


def test_eval_retries_temporary_llm_failures(monkeypatch):
    from pathlib import Path

    from app.safety.risk.evaluation import load_cases
    from scripts import eval_risk

    monkeypatch.setattr(eval_risk.time, "sleep", lambda _: None)
    cases = load_cases(Path("tests/data/risk_cases_llm_gerekli_tr.jsonl"))[:1]
    flaky = FlakyLLM(failures=2)
    _, details, calls, _ = eval_risk.run("combined", cases, flaky, retry_waits=(1, 1, 1))

    assert not details[0]["llm_error"]
    assert details[0]["retries"] == 2
    assert calls == 1  # gizlilik sayacı tekrarları ayrıca saymaz
