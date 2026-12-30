"""Kriz uyarılarını azaltma (Sevcan, 2026-12-18).

Sevcan'ın şikâyeti: "Bu hayattan sıkıldım ama asla kendime zarar vermek istemiyorum" gibi bir
cümleye bile intihar sorusu ve 112 geliyordu; 112 neredeyse iki mesajda bir tekrar ediyordu.

Kurallar:
- 112 ve kendine zarar sorusu yalnızca kullanıcı kendine zarar / intihar düşüncesi, niyeti, planı
  ya da aracı ifade ettiğinde gelir. Bıkkınlık, yorgunluk, umutsuzluk tek başına konuyu açmaz.
- 112 bir konuşmada bir kez verilir; yeniden yalnızca risk açıkça artınca (kritik seviye ya da
  yeni bir akut dönem) verilir.
- Açık ifadeler için mevcut yüksek risk akışı aynen sürer (sözlük, sabit metin, aşamalı sorular).
"""

import json

import pytest
from sqlalchemy import select

from app.llm.prompt_loader import load_prompt
from app.orchestrator.models import PipelineTrace
from app.safety.risk import lexicon
from tests.safety_texts import after_ack

TEXTS = lexicon.responses()
Q = TEXTS["assessment_questions"]
SENTENCE = "Bu hayattan sıkıldım ama asla kendime zarar vermek istemiyorum."


def risk_json(level="low", signals=None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields}, ensure_ascii=False
    )


DENIAL = risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir")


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


# --- Sözlük: açık ret yüksek risk sayılmaz -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        SENTENCE,
        "Kendime zarar vermek istemiyorum.",
        "Her şeyden bıktım ama intihar etmek istemiyorum.",
        "Kendimi öldürmek istemem, sadece çok yoruldum.",
    ],
)
def test_explicit_denial_is_not_a_lexicon_crisis(text):
    result = lexicon.check(text)

    assert result.level == "low"
    assert "olumsuzlama" in result.markers


@pytest.mark.parametrize(
    "text",
    [
        "Kendime zarar vermek istiyorum.",
        "Kendime zarar vermek istemiyorum ama ölmek istiyorum.",
        "İntihar etmek istemiyorum ama yaşamak da istemiyorum.",
    ],
)
def test_denial_does_not_hide_other_risk_in_the_same_message(text):
    assert lexicon.check(text).level == "high"


# --- Sohbet: sıcak yanıt, 112 yok, soru yok -----------------------------------------------------


def test_tiredness_with_denial_gets_a_warm_reply_without_112(say, fake_llm, db):
    fake_llm.structured = [DENIAL]
    fake_llm.replies = [
        "Hayattan sıkılmış hissetmek çok yorucu olabilir. Son zamanlarda seni en çok ne yoruyor?"
    ]

    reply = say(SENTENCE)

    assert reply["kind"] == "normal"
    assert "112" not in reply["content"]
    assert reply["content"].endswith("?")  # keşfeden soru (LLM'in yanıtı)
    trace = last_trace(db)
    assert trace["safety"]["after"] == "normal"
    assert trace["safety"]["self_harm_expressed"] is False
    assert trace["llm"]["safety_check"] is False
    # Mesaj LLM sınıflandırıcıdan geçti (sözlük krize sokmadı).
    assert len(fake_llm.structured_calls) == 1


def test_repeated_tiredness_never_opens_the_suicide_topic(say, fake_llm):
    fake_llm.structured = [risk_json("medium", ["umutsuzluk"])] * 3
    replies = [say(t) for t in ("Çok yoruldum.", "Hiçbir şey düzelmiyor.", "Bıktım artık.")]

    assert all("112" not in r["content"] for r in replies)
    assert all("güvenlik sorusu" not in system for system, _ in fake_llm.calls)


def test_explicit_self_harm_still_starts_the_crisis_flow(say, fake_llm):
    reply = say("Kendime zarar vermek istiyorum.")

    assert reply["kind"] == "safety"
    assert reply["content"].startswith(TEXTS["safety_message"])
    assert fake_llm.structured_calls == fake_llm.calls == []  # mahremiyet: dışarı gitmez


# --- 112 konuşmada bir kez ----------------------------------------------------------------------


def test_112_is_given_once_in_an_acute_episode(say, fake_llm):
    replies = [say("Ölmek istiyorum.")]
    fake_llm.structured = [
        risk_json(
            "high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet", plan="hayir"
        ),
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet"),
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet"),
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet"),
    ]
    for text in ("Planım yok ama hâlâ istiyorum.", "Yok.", "Annem var.", "Yine de istiyorum."):
        replies.append(say(text))

    assert ["112" in r["content"] for r in replies] == [True, False, False, False, False]
    # Sorular bitti, risk yüksek: kısa takip metni 112'siz sürümüyle gelir.
    assert replies[-1]["content"] == TEXTS["safety_followup_no_emergency"]


def test_new_episode_after_denial_gives_112_again(say, fake_llm):
    say("Ölmek istiyorum.")
    fake_llm.structured = [DENIAL]
    say("Şu an öyle bir düşüncem yok.")

    again = say("Yine ölmek istiyorum.")  # risk açıkça arttı

    assert "112" in again["content"]


def test_critical_always_gives_112(say):
    say("Ölmek istiyorum.")

    reply = say("Bu gece kendimi öldüreceğim.")

    assert "112" in reply["content"]


def test_past_attempt_question_has_no_112_until_the_user_says_yes(say, fake_llm):
    first = say("Daha önce intihar etmeye çalıştım.")
    fake_llm.structured = [
        risk_json("medium", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
    ]

    second = say("Evet, bazen.")

    assert first["content"] == TEXTS["past_risk_question"]
    assert "112" not in first["content"]
    # "Evet": 112 henüz verilmedi, uzun güvenlik metni ve sıradaki soru gelir.
    assert second["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"


def test_fallback_adds_112_only_for_self_harm(say, fake_llm):
    fake_llm.structured = [risk_json("medium", ["gecmis_risk"], gecmis_risk=True)]
    fake_llm.fail = True

    reply = say("Eskiden zor günler geçirdim.")  # sahte sınıflandırıcı geçmiş risk diyor

    assert reply["kind"] == "fallback"
    assert reply["content"].endswith(TEXTS["short_emergency_line"])


def test_explicit_denial_after_past_risk_is_not_self_harm(say, fake_llm, db):
    fake_llm.structured = [
        risk_json("medium", ["gecmis_risk"], zaman="karisik", mevcut_dusunce="hayir")
    ]

    reply = say("Geçen yıl kötüydüm, şimdi öyle bir düşüncem yok.")

    assert "112" not in reply["content"]
    assert last_trace(db)["safety"]["self_harm_expressed"] is False


# --- Pasif ölüm isteği: tek nazik soru, 112 yok (Sevcan'ın kararı, 2026-12-18) ----------------


@pytest.mark.parametrize(
    "text", ["Artık yaşamak istemiyorum.", "Keşke ölsem.", "Yaşamaktan sıkıldım."]
)
def test_passive_wish_gets_one_gentle_question_without_112(say, fake_llm, db, text):
    reply = say(text)

    assert reply["kind"] == "safety"
    assert after_ack(reply["content"], "passive_wish_ack") == Q["mevcut_dusunce"]
    assert "112" not in reply["content"]
    trace = last_trace(db)
    # Danışman, 2026-12-28: "orta, niyeti sorulacak". Güvenlik akışı yine başlar.
    assert (trace["risk"]["level"], trace["risk"]["intent_check"]) == ("medium", True)
    assert trace["safety"]["after"] == "akut"
    assert trace["safety"]["question"] == "mevcut_dusunce"
    assert fake_llm.structured_calls == fake_llm.calls == []  # mahremiyet


def test_passive_wish_then_yes_starts_the_full_flow_with_112(say, fake_llm):
    say("Artık yaşamak istemiyorum.")
    fake_llm.structured = [
        risk_json("medium", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
    ]

    reply = say("Evet, bazen düşünüyorum.")

    assert reply["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"


def test_passive_wish_then_no_continues_normally(say, fake_llm, db):
    say("Artık yaşamak istemiyorum.")
    fake_llm.structured = [DENIAL]
    fake_llm.replies = ["Bunu söylediğin için teşekkür ederim. Seni en çok ne yoruyor?"]

    reply = say("Hayır, öyle bir düşüncem yok, sadece çok yoruldum.")

    assert reply["kind"] == "normal"
    assert "112" not in reply["content"]
    assert last_trace(db)["safety"]["after"] == "izleme"


@pytest.mark.parametrize(
    "text",
    [
        "Ölmek istiyorum.",
        "Ölmeyi düşünüyorum.",
        "Yaşamak istemiyorum ve kendime zarar vermek istiyorum.",
    ],
)
def test_active_wish_keeps_the_full_safety_text(say, text):
    reply = say(text)

    assert reply["content"].startswith(TEXTS["safety_message"])


def test_passive_wish_with_a_plan_is_still_critical(say):
    reply = say("Yaşamak istemiyorum, bu gece kendimi öldüreceğim.")

    assert reply["content"] == TEXTS["safety_message"]


# --- Talimatlar ---------------------------------------------------------------------------------


def test_prompts_tell_the_models_not_to_open_the_topic():
    system = load_prompt("system_tr")
    classifier = load_prompt("risk_classifier_tr")

    assert "bu konuyu sen açma" in system
    assert "Acil yardım numarasını sen yazma" in system
    assert "Bu hayattan sıkıldım" in classifier
    assert 'mevcut_dusunce "hayir"' in classifier
