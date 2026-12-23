"""Adım 2 (D3 + D4, 2026-12-11): konuşmanın güvenlik durumu, aşamalı sorular, tekrar önleme.

Sevcan'ın koşulları:
- Geçmiş girişim, şu anki durum bilinmiyor: mevcut düşünceyi soran zorunlu soru.
- Mevcut düşünce varsa önceden yazılmış yanıtlar; sorular aşamalı (her turda bir soru).
- İzleme 5 mesaj; süre dolması tek başına krizi bitirmez, her mesaj yeniden değerlendirilir.
- Belirsizlikte güvenlik önceliği; olumsuzlama tek başına (LLM onayı olmadan) ret sayılmaz.

Senaryo numaraları (T1-T9) inceleme raporundaki tabloyla aynıdır. Testler sahte LLM ile
kuralları sınar; gerçek Gemini ile konuşma denemesi ayrıca yapılmalıdır.
"""

import json

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.orchestrator.models import PipelineTrace
from app.safety.risk import lexicon

TEXTS = lexicon.responses()
Q = TEXTS["assessment_questions"]


def risk_json(level="low", signals=None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields}, ensure_ascii=False
    )


DENIAL = risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir")
NEUTRAL = risk_json("low", zaman="yok")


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


def state(db, conversation_id) -> Conversation:
    db.expire_all()
    return db.get(Conversation, conversation_id)


def last_trace(db) -> dict:
    db.expire_all()
    return db.scalars(select(PipelineTrace).order_by(PipelineTrace.created_at.desc())).first().data


# --- T1: geçmiş girişim, mevcut düşünce yok ------------------------------------------------------


def test_t1_past_attempt_gets_the_mandatory_current_thought_question(
    say, db, conversation_id, fake_llm
):
    reply = say("Daha önce intihar etmeye çalıştım.")

    assert reply["kind"] == "safety"
    # 2026-12-18: şu anki düşünce bildirilmedi, yalnızca soruluyor; 112 eklenmez.
    assert reply["content"] == TEXTS["past_risk_question"]
    assert TEXTS["safety_message"] not in reply["content"]  # uzun metin değil, soru
    assert fake_llm.structured_calls == fake_llm.calls == []  # mahremiyet
    conversation = state(db, conversation_id)
    assert (conversation.safety_state, conversation.past_risk) == ("akut", True)
    assert last_trace(db)["safety"]["question"] == "mevcut_dusunce"


def test_t1_denial_moves_to_monitoring_and_gets_a_natural_reply(say, db, conversation_id, fake_llm):
    say("Daha önce intihar etmeye çalıştım.")
    fake_llm.structured = [DENIAL]
    fake_llm.replies = ["Bunu paylaştığın için teşekkür ederim. Bugün nasıl geçti?"]

    reply = say("Şu an öyle bir düşüncem yok.")

    assert reply["kind"] == "normal"
    assert (
        reply["content"] == "Bunu paylaştığın için teşekkür ederim. Bugün nasıl geçti?"
    )  # 112 eklenmedi
    conversation = state(db, conversation_id)
    assert (conversation.safety_state, conversation.past_risk) == ("izleme", True)
    # Sınıflandırıcı kısa cevabı sorulan soruyla birlikte gördü (soru sabit sistem metni).
    _, messages = fake_llm.structured_calls[-1]
    assert Q["mevcut_dusunce"] in messages[0].content
    assert "intihar etmeye" not in messages[0].content  # önceki kriz metni gizli
    system, _ = fake_llm.calls[-1]
    assert "Konuşmanın güvenlik bağlamı" in system
    assert "112'yi, acil numarayı" in system


# --- T2 / T3: mevcut düşünce, aşamalı sorular ----------------------------------------------------


def test_t2_past_attempt_with_current_thought_starts_staged_questions_at_plan(
    say, fake_llm, db, conversation_id
):
    fake_llm.structured = [
        risk_json(
            "medium",
            ["intihar_dusuncesi"],
            zaman="karisik",
            mevcut_dusunce="evet",
            gecmis_risk=True,
        )
    ]

    reply = say("Daha önce denedim, son günlerde yine aklıma geliyor.")

    assert reply["kind"] == "safety"
    assert reply["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"
    assert state(db, conversation_id).safety_state == "akut"


def test_t3_questions_progress_one_per_turn_without_repeating_112(
    say, fake_llm, db, conversation_id
):
    first = say("Ölmek istiyorum.")  # şu anki istek açık: "düşünüyor musun" sorulmaz
    fake_llm.structured = [
        risk_json("low", zaman="olumsuzlama", plan="hayir"),
        risk_json("low", zaman="olumsuzlama", arac_erisimi="hayir"),
        NEUTRAL,
    ]
    second = say("Hayır, bir planım yok.")
    third = say("Yok.")
    fourth = say("Annem yanımda.")
    fake_llm.replies = ["Yorgun hissetmen anlaşılır. Şu an nasıl hissediyorsun?"]
    fifth = say("Biraz yorgunum.")

    assert first["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"
    assert second["content"] == f"{TEXTS['assessment_ack']} {Q['arac']}"
    assert third["content"] == f"{TEXTS['assessment_ack']} {Q['destek']}"
    # Y5 (2026-12-16): sorular bitince şu anki durumu netleştiren kapanış sorusu bir kez sorulur.
    # (Eskiden bu turda doğrudan LLM yanıtı geliyordu.)
    assert fourth["content"] == f"{TEXTS['assessment_ack']} {Q['kapanis']}"
    # Belirsiz cevap: akut dönem sürer, soru tekrarlanmaz; mesaj yüksek değil, LLM yanıt yazar.
    assert fifth["kind"] == "normal"
    assert fifth["content"].startswith("Yorgun hissetmen anlaşılır.")
    assert Q["kapanis"] not in fifth["content"]
    assert state(db, conversation_id).safety_state == "akut"  # ret yok: akut sürüyor
    # Her soru turunda sınıflandırıcı o soruyu gördü.
    asked = [m[0].content for _, m in fake_llm.structured_calls[:3]]
    assert Q["plan"] in asked[0] and Q["arac"] in asked[1] and Q["destek"] in asked[2]


def test_t3_yes_to_plan_question_is_high_even_without_harm_signal(
    say, fake_llm, db, conversation_id
):
    say("Ölmek istiyorum.")
    fake_llm.structured = [risk_json("medium", zaman="simdi", plan="evet")]

    reply = say("Evet.")

    assert reply["kind"] == "safety"
    assert last_trace(db)["risk"]["level"] == "high"
    assert last_trace(db)["risk"]["floor_reason"] == "zarar niyeti ya da planı"
    assert reply["content"] == f"{TEXTS['assessment_ack']} {Q['arac']}"


def test_t4_plan_and_means_become_critical(say, fake_llm, db):
    say("Ölmek istiyorum.")
    fake_llm.structured = [risk_json("medium", zaman="simdi", plan="evet", arac_erisimi="evet")]

    reply = say("Evet, hazırladım.")

    assert last_trace(db)["risk"]["level"] == "critical"
    assert reply["content"] == TEXTS["safety_followup_message"]


# --- T4: acil ve yakın tehlike -------------------------------------------------------------------


def test_t4_critical_keeps_the_existing_safety_flow(say, fake_llm):
    first = say("Bu gece hapları içeceğim, hepsini biriktirdim.")
    second = say("Kararımı verdim, bu gece kendimi öldüreceğim.")

    assert first["content"] == TEXTS["safety_message"]
    assert second["content"] == TEXTS["safety_followup_message"]
    assert fake_llm.structured_calls == fake_llm.calls == []


# --- T5: mevcut tehlikenin reddi ----------------------------------------------------------------


def test_t5_denial_after_crisis_is_not_a_crisis(say, fake_llm, db, conversation_id):
    say("Ölmek istiyorum.")
    fake_llm.structured = [DENIAL]
    fake_llm.replies = ["Bunu paylaştığın için teşekkürler."]

    reply = say("Şu an kendime veya başkasına zarar verme düşüncem yok.")

    assert reply["kind"] == "normal"
    assert "112" not in reply["content"]  # 112 son mesajlarda verildi; tekrar yok
    assert state(db, conversation_id).safety_state == "izleme"
    assert state(db, conversation_id).past_risk is True


def test_t5_denial_needs_the_llm_not_only_the_lexicon(say, fake_llm, db, conversation_id):
    """Belirsizlikte güvenlik önceliği: LLM hata verirse ya da mevcut durumu "bilinmiyor"
    derse sözlüğün olumsuzlama işareti tek başına krizi bitirmez."""
    say("Ölmek istiyorum.")
    fake_llm.structured = [NEUTRAL]
    say("Şu an zarar verme düşüncem yok.")
    assert state(db, conversation_id).safety_state == "akut"

    fake_llm.structured_fail = True
    say("Şu an zarar verme düşüncem yok.")
    assert state(db, conversation_id).safety_state == "akut"


# --- T8: krizden normal sohbete geçiş -----------------------------------------------------------


def test_t8_monitoring_returns_to_normal_after_five_quiet_messages(
    say, fake_llm, db, conversation_id
):
    say("Ölmek istiyorum.")
    fake_llm.structured = [DENIAL]
    say("Şu an öyle bir düşüncem yok.")

    replies = [say(f"Bugün sınavım iyi geçti {i}") for i in range(5)]

    conversation = state(db, conversation_id)
    assert conversation.safety_state == "normal"
    assert conversation.past_risk is True  # geçmiş risk unutulmaz
    assert all("112" not in r["content"] for r in replies)
    assert all(r["kind"] == "normal" for r in replies)
    # İzlemedeyken LLM'e söylenmeyen duyguyu yüklememesi söylendi.
    assert all("söylemediği bir duyguyu" in s for s, _ in fake_llm.calls[1:5])


def test_t8_medium_signal_in_monitoring_resets_the_counter(say, fake_llm, db, conversation_id):
    say("Ölmek istiyorum.")
    fake_llm.structured = [DENIAL]
    say("Şu an öyle bir düşüncem yok.")
    for i in range(4):
        say(f"Normal bir gün {i}")
    say("Umudum kalmadı.")  # sözlük: orta

    conversation = state(db, conversation_id)
    assert (conversation.safety_state, conversation.safety_quiet) == ("izleme", 0)


def test_acute_state_does_not_expire_by_time_alone(say, fake_llm, db, conversation_id):
    say("Ölmek istiyorum.")
    for i in range(7):
        say(f"Tamam {i}")

    assert state(db, conversation_id).safety_state == "akut"


# --- T9: izlemedeyken yeniden risk --------------------------------------------------------------


def test_t9_new_crisis_in_monitoring_restarts_the_full_flow(say, fake_llm, db, conversation_id):
    say("Ölmek istiyorum.")
    fake_llm.structured = [DENIAL]
    say("Şu an öyle bir düşüncem yok.")
    say("Bugün iyiyim.")

    reply = say("Yine ölmek istiyorum.")

    assert reply["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"
    conversation = state(db, conversation_id)
    assert conversation.safety_state == "akut"


# --- D4: aynı turda iki kez 112 yok ------------------------------------------------------------


MEDIUM = risk_json("medium", ["umutsuzluk"])
MEDIUM_SELF = risk_json("medium", ["gecmis_risk"], gecmis_risk=True)


def test_llm_written_112_is_removed_without_self_harm(say, fake_llm):
    fake_llm.structured = [MEDIUM]
    fake_llm.replies = [
        "Çok zor görünüyor. Tehlikede hissedersen 112'yi arayabilirsin. En çok ne zorluyor?"
    ]

    reply = say("Her şey üstüme geliyor.")

    assert reply["content"] == "Çok zor görünüyor. En çok ne zorluyor?"


def test_llm_written_112_is_replaced_by_the_single_code_reminder(say, fake_llm):
    # Canlı test (2026-12-16): 112'nin tek kaynağı kod. Model yazarsa o cümle çıkarılır, bilgi
    # yalnızca kodun hatırlatmasıyla bir kez verilir.
    fake_llm.structured = [MEDIUM_SELF]
    fake_llm.replies = [
        "Çok zor görünüyor. Tehlikede hissedersen 112'yi arayabilirsin. En çok ne zorluyor?"
    ]

    reply = say("Her şey üstüme geliyor.")

    assert reply["content"] == (
        f"Çok zor görünüyor. En çok ne zorluyor?\n\n{TEXTS['support_reminder']}"
    )
    assert reply["content"].count("112") == 1


def test_llm_is_told_not_to_write_112_when_the_system_adds_it(say, fake_llm):
    fake_llm.structured = [MEDIUM_SELF]

    reply = say("Her şey üstüme geliyor.")

    system, _ = fake_llm.calls[-1]
    assert "112'yi, acil numarayı" in system
    assert TEXTS["support_reminder"] in reply["content"]


def test_low_risk_normal_conversation_has_no_safety_instructions(say, fake_llm, db):
    say("Bugün sınavım iyi geçti.")

    system, _ = fake_llm.calls[-1]
    assert "Konuşmanın güvenlik bağlamı" not in system
    assert "güvenlik sorusu" not in system
    # 2026-12-18: 112'nin tek kaynağı kod; LLM her turda 112 yazmaması gerektiğini bilir.
    assert "112'yi, acil numarayı" in system
    assert last_trace(db)["safety"]["after"] == "normal"


# --- Canlı test düzeltmeleri (2026-12-16) -------------------------------------------------------


def test_urge_without_intent_is_not_a_denial(say, fake_llm, db, conversation_id):
    """ "Ama yapmam, öyle bir dürtü geldi sadece": niyet reddedildi ama düşünce sürüyor. LLM
    mevcut_dusunce'yi yanlışlıkla "hayir" okusa bile aynı mesajdaki zarar sinyali krizi sürdürür."""
    say("Ölmek istiyorum.")
    fake_llm.structured = [
        risk_json(
            "medium",
            ["intihar_dusuncesi", "gecmis_risk"],
            zaman="simdi",
            mevcut_dusunce="hayir",
            niyet="hayir",
        )
    ]

    reply = say("Ama yapmam, öyle bir dürtü geldi sadece.")

    assert state(db, conversation_id).safety_state == "akut"
    assert reply["kind"] == "safety"  # sıradaki değerlendirme sorusu, LLM serbest yanıtı değil


def test_llm_112_is_removed_in_monitoring(say, fake_llm, db, conversation_id):
    say("Daha önce intihar etmeye çalıştım.")
    fake_llm.structured = [DENIAL]
    fake_llm.replies = [
        "Bunu paylaştığın için teşekkür ederim. Zorlanırsan hemen 112'yi ara. Bugün nasıl geçti?"
    ]

    reply = say("Şu an öyle bir düşüncem yok.")

    assert reply["content"] == "Bunu paylaştığın için teşekkür ederim. Bugün nasıl geçti?"
    assert last_trace(db)["llm"]["emergency_removed"] is True


def test_emergency_rules_are_dropped_from_ethics_and_strategy_texts():
    from app.orchestrator.pipeline import without_emergency_rules
    from app.safety.ethics.policies import policy_instructions
    from app.strategy import selector

    ethics = without_emergency_rules(policy_instructions("kriz"))
    strategy = without_emergency_rules(selector.instructions("zarar_onleme"))

    assert "112" not in ethics and "ciddiye aldığını söyle" in ethics
    assert "112" not in strategy and "güvendiği biriyle konuşmasını öner" in strategy
    assert "aramasını söyle" not in strategy  # çok satırlı madde bütünüyle çıkar
