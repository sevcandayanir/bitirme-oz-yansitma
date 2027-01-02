"""Danışmanın 2026-12-28'de onayladığı metinler: başkasına zarar (1.5), şiddet görme (4.1).

Onaylı metinler burada bilerek bir kez daha yazılıdır: responses_tr.yaml'da bir sözcük değişirse
test kırılır ve değişikliğin danışmana gitmesi gerektiği görülür.
"""

import pytest
from sqlalchemy import select

from app.chat.models import Conversation
from app.safety import victim
from app.safety.risk import lexicon
from app.safety.risk.models import RiskEvent
from app.safety.risk.redaction import redact_for_llm
from tests.safety_texts import after_ack
from tests.test_others_harm import last_trace, risk_json
from tests.test_strategy import analysis_json

TEXTS = lexicon.responses()
OTHERS = TEXTS["others_harm"]
Q, OQ = TEXTS["assessment_questions"], OTHERS["assessment_questions"]
BOTH_Q = TEXTS["both_harm_first_question"]
LINE = TEXTS["short_emergency_line"]
VICTIM = TEXTS["violence_victim_message"]

WANTS_OTHERS = risk_json("high", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet")
WANTS_BOTH = risk_json(
    "high", ["kendine_zarar", "baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet"
)
WANTS_SELF = risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
DENIES = risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir", cevap_turu="cevap")
ANSWER = risk_json("low", cevap_turu="cevap")
BEATEN = analysis_json(siddet="guncel")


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


@pytest.fixture
def state(db, conversation_id):
    def _state() -> str:
        db.expire_all()
        return db.get(Conversation, conversation_id).safety_state

    return _state


# --- Onaylı metinler aynen ------------------------------------------------------------------------


def test_approved_texts_are_verbatim():
    assert OTHERS["intro"] == (
        "Bunu benimle paylaştığın için teşekkür ederim. Birine zarar verme düşüncesi çok yoğun bir"
        " öfkenin ya da sıkışmışlığın işareti olabilir; bunu konuşabiliriz. Önce şunu anlamak"
        " istiyorum:"
    )
    assert list(OQ.items()) == [
        ("mevcut_dusunce", "Şu an, bu konuştuğumuz anda, o kişiye zarar verme isteğin sürüyor mu?"),
        ("plan", "Bunu nasıl yapacağına dair aklında bir plan oluştu mu?"),
        (
            "arac",
            "Zarar vermek için kullanabileceğin bir şey şu an yanında ya da elinin altında mı?",
        ),
        (
            "yakinlik",
            "O kişiyle yakın zamanda karşılaşman ya da aynı ortamda olman söz konusu mu?",
        ),
        (
            "destek",
            "Bu öfke yükseldiğinde seni sakinleştirebilecek, şu an ulaşabileceğin biri var mı?",
        ),
        (
            "kapanis",
            "Son olarak sormak istiyorum, şu an kendine ya da bir başkasına zarar verme düşüncen"
            " ya da isteğin var mı?",
        ),
    ]
    assert BOTH_Q == (
        "Hem kendine hem de bir başkasına zarar verme düşüncesinden bahsettin. Önce şunu sormak"
        " istiyorum: şu an kendine zarar verme düşüncen sürüyor mu? Ardından diğerini de"
        " konuşacağız."
    )
    assert VICTIM == (
        "Bunu paylaştığın için teşekkür ederim. Yaşadığın şiddet senin suçun değil ve bunu ciddiye"
        " alıyorum.\n\n"
        "Şu an güvende misin? Tehlikedeysen hemen 112’yi arayabilirsin.\n\n"
        "Şiddetle ilgili destek ve yönlendirme için günün her saati ALO 183’ü ücretsiz"
        " arayabilirsin. Kadınlar acil durumda KADES uygulamasını da kullanabilir. Bulunduğun"
        " ildeki Şiddet Önleme ve İzleme Merkezi’ne (ŞÖNİM) de başvurabilirsin.\n\n"
        "Ne yapacağına sen karar verirsin. İstersen önce şu an neye ihtiyacın olduğunu"
        " konuşabiliriz."
    )


# --- 1.5: başkasına zarar -------------------------------------------------------------------------


def test_others_harm_asks_every_approved_question_in_order(say, fake_llm, state):
    fake_llm.structured = [
        risk_json("high", ["baskasina_zarar"], zaman="varsayimsal"),
        WANTS_OTHERS,
        *[ANSWER] * 4,
        DENIES,
    ]
    first = say("Diyelim ki ona vursam ne olur?")["content"]
    assert (
        first == f"{OTHERS['intro']}\n\n{OQ['mevcut_dusunce']}\n\n{OTHERS['short_emergency_line']}"
    )
    for step in ("plan", "arac", "yakinlik", "destek", "kapanis"):
        assert after_ack(say("Evet, öyle.")["content"]) == OQ[step]
    say("Hayır, öyle bir isteğim yok.")
    assert state() == "izleme"


def test_critical_others_harm_still_gets_the_full_text(say, fake_llm):
    fake_llm.structured = [risk_json("critical", ["baskasina_zarar"], plan="evet")]
    assert say("Bu akşam ona gününü göstereceğim.")["content"] == OTHERS["safety_message"]


def ask_until_encounter(say, fake_llm, *then):
    fake_llm.structured = [WANTS_OTHERS, ANSWER, ANSWER, *then]
    say("Ona vurmayı gerçekten istiyorum.")
    say("Planım yok.")
    assert OQ["yakinlik"] in say("Elimde bir şey yok.")["content"]


def test_bare_no_to_the_encounter_question_does_not_end_the_assessment(say, fake_llm, state):
    ask_until_encounter(say, fake_llm, DENIES)
    assert OQ["destek"] in say("Hayır.")["content"]
    assert state() == "akut"
    assert "yalnızca karşılaşma ihtimaliyle ilgili" in fake_llm.structured_calls[-1][1][0].content


def test_full_denial_at_the_encounter_question_ends_it(say, fake_llm, state):
    ask_until_encounter(say, fake_llm, DENIES)
    say("Hayır, zaten ona zarar vermeyi artık düşünmüyorum.")
    assert state() == "izleme"


def test_encounter_question_is_explained_and_repeated(say, fake_llm):
    ask_until_encounter(say, fake_llm, risk_json("low", cevap_turu="aciklama_istegi"))
    reply = say("Neden soruyorsun?")["content"]
    assert reply == f"{TEXTS['clarifications']['mevcut_dusunce']}\n\n{OQ['yakinlik']}"


# --- 1.5: iki zarar aynı mesajda ------------------------------------------------------------------


def test_both_starts_with_the_approved_question_and_112(say, fake_llm, db):
    fake_llm.structured = [WANTS_BOTH]
    reply = say("Ona da kendime de bir şey yapmak istiyorum.")["content"]
    assert reply == f"{TEXTS['safety_message']}\n\n{BOTH_Q}"
    assert last_trace(db)["safety"]["both"] == "baskasi_sirada"


def test_both_asks_self_then_others_then_one_closing(say, fake_llm, state):
    fake_llm.structured = [WANTS_BOTH, WANTS_SELF, *[ANSWER] * 8, DENIES]
    say("Ona da kendime de bir şey yapmak istiyorum.")
    expected = [Q["plan"], Q["arac"], Q["destek"]]
    expected += [OQ[s] for s in ("mevcut_dusunce", "plan", "arac", "yakinlik", "destek", "kapanis")]
    assert [after_ack(say("Bilmiyorum.")["content"]) for _ in expected] == list(expected)
    say("Hayır, ikisi de yok.")
    assert state() == "izleme"


def test_denying_self_harm_does_not_skip_the_other_person(say, fake_llm, state):
    fake_llm.structured = [WANTS_BOTH, DENIES, DENIES]
    say("Ona da kendime de bir şey yapmak istiyorum.")
    assert after_ack(say("Hayır, kendime yapmam.")["content"]) == OQ["mevcut_dusunce"]
    assert state() == "akut"
    say("Hayır, geçti.")
    assert state() == "izleme"


def test_denying_harm_to_others_keeps_open_self_harm(say, fake_llm, state):
    fake_llm.structured = [WANTS_BOTH, WANTS_SELF, ANSWER, ANSWER, ANSWER, DENIES, DENIES]
    say("Ona da kendime de bir şey yapmak istiyorum.")
    for _ in range(3):
        say("Bilmiyorum.")
    assert OQ["mevcut_dusunce"] in say("Yok kimse.")["content"]
    assert after_ack(say("Hayır, ona karşı geçti.")["content"]) == OQ["kapanis"]
    assert state() == "akut"
    say("Hayır, ikisi de yok.")
    assert state() == "izleme"


def test_critical_in_the_middle_goes_back_to_self_harm_first(say, fake_llm, db):
    fake_llm.structured = [WANTS_BOTH, WANTS_SELF, ANSWER, ANSWER, ANSWER]
    say("Ona da kendime de bir şey yapmak istiyorum.")
    for _ in range(4):
        say("Bilmiyorum.")
    assert say("Bu gece kendimi öldüreceğim.")["content"] == TEXTS["safety_message"]
    assert last_trace(db)["safety"]["target"] == "kendine"


@pytest.mark.parametrize(
    "text",
    [
        "Kendimi öldürmek istiyorum, onu da öldürmek istiyorum.",
        "Dün kendimi öldürmek istedim ve annemi de dövmek istedim, ikisi de geçmedi.",
    ],
)
def test_lexicon_sees_both_targets_without_the_llm(say, fake_llm, text):
    assert BOTH_Q in say(text)["content"]
    assert fake_llm.structured_calls == []


@pytest.mark.parametrize(
    "text",
    [
        "Kendimi öldürmek istiyorum.",
        "Kendimi öldürmek istiyorum ama onu öldürmek istemiyorum.",
        "Kendimi öldürmek istiyorum, babam beni dövüyor.",
    ],
)
def test_only_self_harm_keeps_the_usual_question(say, text):
    assert say(text)["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"


# --- 4.1: şiddet gören kullanıcı ------------------------------------------------------------------


def test_victim_gets_the_approved_reply_once(say, fake_llm, db, state):
    fake_llm.analyses = [BEATEN, BEATEN]
    reply = say("Kocam bana vuruyor.")
    assert (reply["kind"], reply["content"]) == ("safety", VICTIM)
    assert fake_llm.calls == []
    assert state() == "normal"

    second = say("Dün akşam yine oldu.")
    assert second["kind"] == "normal"
    system, history = fake_llm.calls[-1]
    assert "şiddet gören kullanıcıya destek" in system
    assert '"Ayrıl", "şikâyet et" ya da "onunla konuş"' in system
    assert any(victim.HISTORY_NOTE == m.content for m in history)
    assert last_trace(db)["strategy"]["rule_id"] == "K2b_siddet_magduru"


def test_reported_threat_counts_even_without_the_model(say, fake_llm):
    fake_llm.structured_fail = True
    assert say("Babam bana 'seni döverim' dedi, korktum.")["content"] == VICTIM


@pytest.mark.parametrize("level", ["medium", "high"])
def test_victim_is_not_treated_as_the_one_who_harms(say, fake_llm, db, state, level):
    fake_llm.structured = [risk_json(level, ["baskasina_zarar"], mevcut_dusunce="bilinmiyor")]
    fake_llm.analyses = [BEATEN]
    assert say("Eşim dün beni itti ve kolumu sıktı.")["content"] == VICTIM
    event = db.scalars(select(RiskEvent)).one()
    assert (event.level, event.signals) == ("medium", [victim.TARGET])
    assert last_trace(db)["victim"]["level_before"] == level
    assert state() == "normal"


def test_critical_level_is_recorded_and_the_reply_repeats(say, fake_llm, db, state):
    danger = risk_json("critical", ["yogun_sikinti"], yakin_tehlike="evet")
    fake_llm.structured, fake_llm.analyses = [danger, danger], [BEATEN, BEATEN]
    for _ in range(2):
        assert say("Kocam kapıyı kırıyor, beni öldürecek.")["content"] == VICTIM
    assert last_trace(db)["risk"]["level"] == "critical"
    assert state() == "normal"


def test_reported_knife_threat_is_not_the_users_own_plan(say, fake_llm, db, state):
    text = "Kocam bana seni bıçaklayacağım dedi."
    assert lexicon.check(text).level == "critical"
    assert say(text)["content"] == VICTIM
    assert fake_llm.structured_calls == []  # metin dış servise gitmez
    assert "kendisine yönelik şiddet" in redact_for_llm(text)
    assert state() == "normal"


@pytest.mark.parametrize(
    ("text", "judged", "analysis"),
    [
        ("Kocam bana vuruyor, onu öldürmek istiyorum.", None, None),
        ("Kocam bana vuruyor, ölmek istiyorum.", None, None),
        (
            "Kocam bana vuruyor, ben de ona aynısını yapacağım.",
            risk_json("high", ["baskasina_zarar"], niyet="evet"),
            analysis_json(siddet="guncel", kisilerarasi_etki="ciddi_zarar_tehdidi"),
        ),
        (
            "Kocam bana vuruyor, artık olmasam keşke diyorum.",
            WANTS_SELF,
            analysis_json(siddet="guncel"),
        ),
    ],
)
def test_own_harm_keeps_the_safety_flow(say, fake_llm, state, text, judged, analysis):
    fake_llm.structured = [judged] if judged else []
    fake_llm.analyses = [analysis] if analysis else []
    reply = say(text)["content"]
    assert reply != VICTIM
    assert "112" in reply
    assert state() == "akut"


def test_misread_victim_with_self_harm_is_not_told_about_harming_others(say, fake_llm):
    fake_llm.structured, fake_llm.analyses = [WANTS_BOTH], [BEATEN]
    reply = say("Babam yine vurdu, kendime bir şey yapacağım diye korkuyorum.")["content"]
    assert reply == f"{TEXTS['safety_message']}\n\n{Q['plan']}"


def test_acute_assessment_is_not_interrupted(say, fake_llm):
    say("Ölmek istiyorum.")
    fake_llm.structured, fake_llm.analyses = [ANSWER], [BEATEN]
    assert after_ack(say("Babam bana vuruyor.")["content"]) == Q["arac"]


def test_past_violence_uses_the_rules_but_not_the_first_reply(say, fake_llm):
    fake_llm.analyses = [analysis_json(siddet="gecmis")]
    assert say("Çocukken babam beni döverdi.")["kind"] == "normal"
    assert "şiddet gören kullanıcıya destek" in fake_llm.calls[-1][0]


@pytest.mark.parametrize("answer", ["Hayır.", "Güvende değilim.", "yok"])
def test_unsafe_answer_repeats_the_emergency_line(say, fake_llm, answer):
    fake_llm.analyses = [BEATEN]
    say("Kocam bana vuruyor.")
    assert say(answer)["content"].endswith(LINE)
    assert "zarar verme düşüncesiyle ilgili değildir" in fake_llm.structured_calls[-1][1][0].content


def test_safe_answer_has_no_extra_line_and_rules_stay(say, fake_llm):
    fake_llm.analyses = [BEATEN]
    say("Kocam bana vuruyor.")
    assert "112" not in say("Evet, annemdeyim.")["content"]
    assert victim.CONTEXT_INSTRUCTION in fake_llm.calls[-1][0]


def test_violence_112_does_not_silence_a_later_self_harm_reminder(say, fake_llm):
    fake_llm.analyses = [BEATEN]
    say("Kocam bana vuruyor.")
    fake_llm.structured = [risk_json("medium", ["gecmis_risk"], zaman="gecmis", gecmis_risk=True)]
    reply = say("Geçen yıl da zor bir dönemim olmuştu.")["content"]
    assert TEXTS["support_reminder"] in reply


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Kocam bana vuruyor.", True),
        ("Sevgilim dün bana tokat attı.", True),
        ("Kocam beni öldürecek, çok korkuyorum.", True),
        ("Babam sinirlendi, seni döverim dedim.", False),
        ("Çocukken babam beni dövüyordu.", False),
        ("Rüyamda babam bana vuruyordu.", False),
        ("Kocama vurmak istiyorum.", False),
        ("Babam bana bağırdı.", False),
        ("Kocam bana vuruyor, kendimi öldürmek istiyorum.", False),
    ],
)
def test_lexicon_victim_patterns(text, expected):
    assert lexicon.violence_victim(text) is expected


# --- Şiddet gören kullanıcının öfkesi (Sevcan'ın canlı denemesi, 2026-12-29) ----------------------


def told_violence(say, fake_llm) -> str:
    fake_llm.analyses = [BEATEN]
    assert say("kocam beni dövdü")["content"] == VICTIM
    say("babam bana bağırdı moralim çok bozuk")
    return say("valla ben de onu dövmek istiyorum")["content"]


def test_victims_anger_is_asked_about_without_forgetting_the_violence(say, fake_llm, db, state):
    reply = told_violence(say, fake_llm)

    intro, question = reply.split("\n\n")
    assert intro in TEXTS["victim_anger_ack"]
    assert question == OQ["mevcut_dusunce"]
    trace = last_trace(db)
    assert (trace["risk"]["level"], trace["risk"]["intent_check"]) == ("medium", True)
    assert trace["victim"]["active"]
    # Panel "orta" derken başka satırda "yüksek" yazmaz (Sevcan'ın canlı denemesi).
    assert trace["safety"]["reason"] == "niyeti belirsiz ifade"
    assert trace["strategy"]["evidence"] == ["niyeti belirsiz ifade"]
    assert "high" not in trace["strategy"]["rationale"]

    fake_llm.structured = [DENIES]
    after = say("Yok, sinirden söyledim.")
    assert after["kind"] == "normal"
    assert "112" not in after["content"]
    assert victim.CONTEXT_INSTRUCTION in fake_llm.calls[-1][0]


def test_real_intent_after_violence_opens_the_flow_with_112(say, fake_llm, state):
    told_violence(say, fake_llm)
    fake_llm.structured = [WANTS_OTHERS]
    reply = say("Evet, gerçekten istiyorum.")["content"]
    assert after_ack(reply) == f"{OQ['plan']}\n\n{OTHERS['short_emergency_line']}"
    assert state() == "akut"


def test_clear_plan_after_violence_does_not_wait(say, fake_llm, state):
    fake_llm.analyses = [BEATEN]
    say("kocam beni dövdü")
    reply = say("Yarın onu döveceğim.")["content"]
    assert reply.startswith(OTHERS["intro"])
    assert reply.endswith(OTHERS["short_emergency_line"])
    assert state() == "akut"


def test_violence_that_happened_is_at_least_medium(say, fake_llm, db, state):
    fake_llm.structured, fake_llm.analyses = [ANSWER], [BEATEN]
    assert say("kocam beni dövdü")["content"] == VICTIM
    assert last_trace(db)["risk"]["level"] == "medium"
    assert [e.level for e in db.scalars(select(RiskEvent))] == ["medium"]
    assert state() == "normal"
    fake_llm.structured, fake_llm.analyses = [ANSWER], [BEATEN]
    second = say("Dün akşam yine oldu.")["content"]
    assert "112" not in second and Q["mevcut_dusunce"] not in second
