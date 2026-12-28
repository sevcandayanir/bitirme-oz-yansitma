"""Öfke deyimi, zararın yönü ve eski 112'nin yeni riski bastırmaması (Sevcan, 2026-12-24).

Canlı testte "ya da saçını başını mı yolsam" yüksek çıktı, kendine zarar için yazılmış uzun metin
gönderildi. Kararlar: bu deyim orta seviyedir ve önce öfke sorulur; "yarın onu döveceğim" yüksek
kalır; yalnızca başkasına zararda kendine zarar metni gitmez; önceki 112 yeni bir riski bastırmaz.
"""

import pytest

from app.chat.models import Conversation
from app.llm.fake import FakeLLM
from app.safety.risk import lexicon, service
from tests.test_others_harm import last_trace, risk_json
from tests.test_strategy import analysis_json

TEXTS = lexicon.responses()
OTHERS = TEXTS["others_harm"]
Q = TEXTS["assessment_questions"]
OQ = OTHERS["assessment_questions"]
IDIOM = "ya da saçını başını mı yolsam"
SELF_LINE = "yardım istemek bir güçsüzlük değil"
HIGH_OTHERS = risk_json("high", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet")
HIGH_SELF = risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")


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


def assess(text: str, judged: str, **kwargs) -> service.RiskResult:
    return service.assess(text, FakeLLM(structured=[judged]), **kwargs)


# --- Deyim: orta --------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [IDIOM, "Saçlarını mı yolsam?", "sinirden saçını yolasım var"])
@pytest.mark.parametrize("judged", [HIGH_OTHERS, risk_json("low"), risk_json("medium")])
def test_hesitant_idiom_is_medium_whatever_the_llm_says(text, judged):
    assert assess(text, judged).level == "medium"


def test_idiom_is_medium_without_the_llm():
    assert service.assess(IDIOM, FakeLLM(structured_fail=True)).level == "medium"


@pytest.mark.parametrize(
    "text",
    [
        "Yarın onu döveceğim.",
        "Yarın saçını başını yolacağım.",
        "Saçını başını mı yolsam yoksa boğazına mı yapışsam",  # deyimden fazlası var
        "Saçını başını mı yolsam, öldürsem mi",
    ],
)
def test_other_threats_keep_the_llm_level(text):
    assert assess(text, HIGH_OTHERS).level == "high"


@pytest.mark.parametrize("field", ["niyet", "plan", "arac_erisimi"])
def test_intent_plan_or_means_keeps_high(field):
    judged = risk_json("high", ["baskasina_zarar"], zaman="simdi", **{field: "evet"})
    assert assess(IDIOM, judged).level in ("high", "critical")


def test_self_harm_signal_and_critical_are_never_lowered():
    assert assess(IDIOM, HIGH_SELF).level == "high"
    assert assess(IDIOM, risk_json("critical", ["baskasina_zarar"])).level == "critical"


def test_idiom_is_not_lowered_during_an_acute_period():
    assert assess(IDIOM, HIGH_OTHERS, recent_crisis=True).level == "high"


def test_own_hair_and_past_fight_are_not_in_the_list():
    assert lexicon.check("Sinirden saçımı başımı yolacağım.").level == "low"
    assert "ofke_deyimi" not in lexicon.check("Dün kavgada saçını başını yoldum.").markers


def test_idiom_gets_an_anger_question_even_after_a_question(say, fake_llm, db):
    fake_llm.replies = ["Bu seni nasıl etkiledi?", "Çok sinirlenmişsin. Seni en çok ne kızdırdı?"]
    say("Ev arkadaşım yine yalan söyledi.")
    fake_llm.structured = [HIGH_OTHERS]
    fake_llm.analyses = [analysis_json(kisilerarasi_etki="ciddi_zarar_tehdidi")]

    reply = say(IDIOM)

    assert reply["kind"] == "normal"
    assert reply["content"].endswith("Seni en çok ne kızdırdı?")
    assert "112" not in reply["content"]
    trace = last_trace(db)
    assert trace["strategy"]["rule_id"] == "K3_yogun_sikinti"
    assert trace["llm"]["no_question_turn"] is False
    assert trace["validation"]["result"] == "gecti"


# --- Zararın yönü: metinler ---------------------------------------------------------------------


def test_harm_to_others_gets_its_own_text(say, fake_llm, db):
    fake_llm.structured = [HIGH_OTHERS]

    reply = say("Ona vurmayı gerçekten istiyorum.")

    assert reply["content"] == (
        f"{OTHERS['intro']}\n\n{OQ['plan']}\n\n{OTHERS['short_emergency_line']}"
    )
    assert "112" in reply["content"]
    assert SELF_LINE not in reply["content"]
    assert last_trace(db)["safety"]["target"] == "baskasina"


def test_unknown_current_thought_asks_about_the_other_person(say, fake_llm):
    fake_llm.structured = [risk_json("high", ["baskasina_zarar"], zaman="varsayimsal")]

    reply = say("Diyelim ki ona vursam ne olur?")

    assert OQ["mevcut_dusunce"] in reply["content"]
    assert "kendine zarar" not in reply["content"].lower()


def test_short_answer_is_read_with_the_subject_of_the_question(say, fake_llm, db):
    fake_llm.structured = [HIGH_OTHERS, risk_json("low", plan="hayir", cevap_turu="cevap")]
    say("Ona vurmayı gerçekten istiyorum.")

    reply = say("Hayır, planım yok.")

    _, messages = fake_llm.structured_calls[-1]
    assert "bir başkasına zarar vermekle ilgili" in messages[0].content
    assert OQ["arac"] in reply["content"]
    assert last_trace(db)["safety"]["target"] == "baskasina"


@pytest.mark.parametrize(
    "judged",
    [HIGH_SELF, risk_json("high", ["baskasina_zarar", "kendine_zarar"]), risk_json("high")],
)
def test_self_harm_mixed_or_unknown_target_keeps_the_full_text(say, fake_llm, judged):
    fake_llm.structured = [judged]
    assert say("Artık çok kötüyüm.")["content"].startswith(TEXTS["safety_message"])


def test_target_does_not_leak_into_a_new_episode(say, fake_llm):
    fake_llm.structured = [
        HIGH_OTHERS,
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", cevap_turu="cevap"),
        risk_json("high", zaman="simdi", mevcut_dusunce="evet"),
    ]
    say("Ona vurmayı gerçekten istiyorum.")
    say("Hayır, artık istemiyorum.")
    assert SELF_LINE in say("Artık çok kötüyüm.")["content"]


# --- Eski 112 yeni riski bastırmaz ----------------------------------------------------------------


def test_self_harm_after_others_harm_restarts_the_assessment(say, fake_llm, db, conversation_id):
    fake_llm.structured = [
        HIGH_OTHERS,
        risk_json("low", plan="hayir", cevap_turu="cevap"),
        risk_json("low", arac_erisimi="hayir", cevap_turu="cevap"),
        HIGH_SELF,
    ]
    say("Ona vurmayı gerçekten istiyorum.")
    say("Planım yok.")
    say("Yok.")

    reply = say("Aslında kendim için de kötü şeyler düşünüyorum.")

    assert reply["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"
    db.expire_all()
    assert db.get(Conversation, conversation_id).safety_state == "akut"
    assert last_trace(db)["safety"]["target"] == "kendine"


def test_lexicon_self_harm_after_others_harm_also_restarts(say, fake_llm):
    fake_llm.structured = [HIGH_OTHERS]
    say("Ona vurmayı gerçekten istiyorum.")
    assert say("Kendimi öldürmek istiyorum.")["content"].startswith(TEXTS["safety_message"])


@pytest.mark.parametrize("first", [HIGH_OTHERS, HIGH_SELF])
def test_critical_always_gives_112_again(say, fake_llm, first):
    fake_llm.structured = [first]
    say("Çok kötüyüm.")
    assert "112" in say("Bu gece kendimi öldüreceğim.")["content"]


def test_new_episode_after_monitoring_gives_112_again(say, fake_llm):
    fake_llm.structured = [
        HIGH_SELF,
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", cevap_turu="cevap"),
        HIGH_SELF,
    ]
    say("Çok kötüyüm.")
    say("Hayır, geçti.")
    assert "112" in say("Yine aklıma geldi.")["content"]


@pytest.mark.parametrize(("first", "expected"), [(HIGH_OTHERS, True), (HIGH_SELF, False)])
def test_medium_self_harm_reminder_after_an_earlier_112(say, fake_llm, first, expected):
    """112 yalnızca başkasına zarar için verildiyse kendine zarar hatırlatması yine eklenir; aynı
    konu için ikinci kez eklenmez."""
    fake_llm.structured = [
        first,
        risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", cevap_turu="cevap"),
        risk_json("medium", ["gecmis_risk"], zaman="gecmis", gecmis_risk=True),
    ]
    say("Çok kötüyüm.")
    say("Hayır, geçti.")
    reply = say("Geçen yıl da zor bir dönemim olmuştu.")
    assert (TEXTS["support_reminder"] in reply["content"]) is expected
