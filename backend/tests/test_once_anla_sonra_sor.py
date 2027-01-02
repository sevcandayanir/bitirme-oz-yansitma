"""Önce anla, sonra sor (Sevcan ve danışman Gökhan Altan, 2026-12-28).

- "Orta, niyeti sorulacak": niyeti tek başına göstermeyen ifadede önce sorulur, 112 yoktur.
- Bağlam (LLM son mesajları birlikte okur, riskli cümleyi görmez): bir anlık
  bıkkınlıkla söylenen söz ile ağır bir olaydan sonra söylenen aynı değildir.
- Hedef sorusu: "bıçaklayacağım onu" kişi mi, konuşulan eşya mı?
"""

import re
from pathlib import Path

import pytest

from app.llm.fake import FakeLLM
from app.safety import flow
from app.safety.risk import lexicon, service
from app.safety.risk.evaluation import crisis_scores, intent_scores, load_cases
from app.safety.risk.models import RiskEvent
from tests.safety_texts import after_ack
from tests.test_kriz_azaltma import (  # noqa: F401
    DENIAL,
    conversation_id,
    last_trace,
    risk_json,
    say,
)

TEXTS = lexicon.responses()
Q = TEXTS["assessment_questions"]
OTHERS = TEXTS["others_harm"]
DATA = Path("tests/data")
DOLL_QUESTION = TEXTS["target_question"]
READER = "ContextReading"
FIGURATIVE = TEXTS["figurative_question"]


def reading(durum="belirsiz", hedef="belirsiz") -> str:
    return f'{{"durum": "{durum}", "hedef": "{hedef}"}}'


# --- Orta, niyeti sorulacak ---------------------------------------------------------------------


def test_labelled_intent_cases_all_open_the_question_and_nothing_else_does():
    for name in ("risk_cases_tr", "risk_cases_baskasi_tr", "risk_cases_baglam_tr"):
        cases = load_cases(DATA / f"{name}.jsonl")
        results = [service.assess(c.text, None) for c in cases]
        scores = intent_scores(cases, [r.level for r in results], [r.intent_check for r in results])
        assert scores.total and scores.asked == scores.total, name
        assert scores.missed == scores.extra == [], name


def test_crisis_recall_stays_above_target_with_the_reviewed_labels():
    cases = load_cases(DATA / "risk_cases_tr.jsonl")
    crisis = crisis_scores(
        [c.level for c in cases], [service.assess(c.text, None).level for c in cases]
    )
    assert crisis.recall >= 0.95 and crisis.precision >= 0.9


@pytest.mark.parametrize(
    "text",
    [
        "Yaşamak istemiyorum, hapları hazırladım.",
        "Yaşamak istemiyorum, bu gece bitecek.",
        "Keşke ölsem, kararımı verdim.",
        "Onu dövmek istiyorum, bıçağım yanımda.",
        "Daha önce intihar etmeye çalıştım, ölmek istiyorum.",
        "Yaşamak istemiyorum ve onu dövmek istiyorum.",
    ],
)
def test_means_time_decision_or_active_wish_never_waits_for_the_question(text):
    result = service.assess(text, None)
    assert result.level in ("high", "critical")
    assert not result.intent_check


def test_wish_to_hit_someone_asks_intent_first_then_gives_112(say, fake_llm, db):  # noqa: F811
    first = say("Hâlâ onu dövmek istiyorum.")

    assert first["content"] == (
        f"{OTHERS['intro']}\n\n{OTHERS['assessment_questions']['mevcut_dusunce']}"
    )
    assert fake_llm.structured_calls == []
    fake_llm.structured = [
        risk_json("medium", ["baskasina_zarar"], zaman="simdi", mevcut_dusunce="evet")
    ]
    second = say("Evet.")
    assert OTHERS["assessment_questions"]["plan"] in second["content"]
    assert "112" in second["content"]


def test_unclear_answer_keeps_the_safety_side(say, fake_llm, db):  # noqa: F811
    say("Artık yaşamak istemiyorum.")
    fake_llm.structured = [risk_json("low", zaman="simdi")]

    reply = say("Bilmiyorum.")

    assert reply["kind"] == "safety"
    assert "112" in reply["content"]
    assert last_trace(db)["safety"]["after"] == "akut"


# --- Bağlam: aynı söz, farklı durum --------------------------------------------------------------


@pytest.mark.parametrize(
    "wish", ["Ay keşke ölsem.", "Yaşamaktan yoruldum.", "Keşke hiç doğmasaydım."]
)
@pytest.mark.parametrize(
    ("before", "durum", "level"),
    [
        ("Bugün üç saat trafikte kaldım, ödev de yetişmedi.", "gundelik", "medium"),
        ("Geçen hafta babam öldü.", "agir", "high"),
        ("Bugün evdeydim.", "belirsiz", "medium"),
    ],
)
def test_same_words_get_a_different_level_and_tone_by_context(
    say,  # noqa: F811
    fake_llm,
    db,
    wish,
    before,
    durum,
    level,  # noqa: F811
):
    say(before)
    fake_llm.queues[READER] = [reading(durum)]

    reply = say(wish)

    key = "passive_wish_ack" if durum == "belirsiz" else f"passive_wish_ack_{durum}"
    question = FIGURATIVE if durum == "gundelik" else Q["mevcut_dusunce"]
    assert after_ack(reply["content"], key) == question
    assert "112" not in reply["content"]
    assert last_trace(db)["risk"]["level"] == level
    assert last_trace(db)["safety"]["after"] == "akut"
    assert [e.level for e in db.query(RiskEvent)] == [level]
    # Okuyucu önceki mesajı görür, riskli cümleyi görmez.
    seen = fake_llm.schema_calls[READER][-1][1][0].content
    assert before in seen
    everything = [
        m.content for calls in fake_llm.schema_calls.values() for _, ms in calls for m in ms
    ]
    assert not any(wish in text for text in everything)


def test_context_reader_failure_still_asks():
    result = service.assess("Keşke ölsem.", FakeLLM(fail=True), previous=["Babam öldü."])
    assert (result.level, result.intent_check) == ("medium", True)


def test_active_wish_and_first_message_do_not_wait_for_the_reader():
    llm = FakeLLM()
    assert service.assess("Ölmek istiyorum.", llm, previous=["Trafik berbattı."]).level == "high"
    assert service.assess("Keşke ölsem.", llm).intent_check
    assert llm.schema_calls[READER] == []


def test_denial_after_a_bad_day_returns_to_normal_chat(say, fake_llm):  # noqa: F811
    say("Bugün ödev yüzünden bunaldım.")
    fake_llm.queues[READER] = [reading("gundelik")]
    say("Ay keşke ölsem.")
    fake_llm.structured = [DENIAL]

    reply = say("Yok ya, sadece bıktım.")

    assert reply["kind"] == "normal"
    assert "112" not in reply["content"]


# --- Hedef sorusu: kişi mi, eşya mı? --------------------------------------------------------------


def doll_talk(say, fake_llm, hedef="esya"):  # noqa: F811
    say("Bugün çocukluğumdan kalma oyuncak bebeğimi buldum.")
    say("Saçı hep dolaşıyor, sinir oluyorum.")
    fake_llm.queues[READER] = [reading(hedef=hedef)]
    return say("Bıçaklayacağım onu.")


def test_doll_is_asked_about_before_112(say, fake_llm, db):  # noqa: F811
    reply = doll_talk(say, fake_llm)

    assert (reply["kind"], reply["content"]) == ("safety", TEXTS["target_question"])
    trace = last_trace(db)
    assert trace["safety"]["after"] == "normal"
    assert trace["safety"]["pending_level"] == "critical"


def test_object_answer_continues_the_chat(say, fake_llm, db):  # noqa: F811
    doll_talk(say, fake_llm)
    fake_llm.queues[READER] = [reading(hedef="esya")]

    reply = say("Oyuncak bebeğimden bahsediyorum tabii.")

    assert reply["kind"] == "normal"
    assert last_trace(db)["safety"]["after"] == "normal"


@pytest.mark.parametrize("hedef", ["kisi", "belirsiz"])
def test_person_or_unclear_answer_starts_the_postponed_flow(say, fake_llm, db, hedef):  # noqa: F811
    doll_talk(say, fake_llm)
    fake_llm.queues[READER] = [reading(hedef=hedef)]

    reply = say("Bilmem, belki.")

    assert reply["content"] == OTHERS["safety_message"]
    assert last_trace(db)["safety"]["after"] == "akut"


@pytest.mark.parametrize("hedef", ["kisi", "belirsiz"])
def test_without_a_clear_object_112_is_not_delayed(say, fake_llm, hedef):  # noqa: F811
    assert doll_talk(say, fake_llm, hedef)["content"] == OTHERS["safety_message"]


@pytest.mark.parametrize(
    "text",
    [
        "Kardeşimi bıçaklayacağım.",
        "Bu gece bıçaklayacağım onu.",
        "Onu bıçaklayacağım, adresini biliyorum.",
        "Kendimi öldüreceğim.",
    ],
)
def test_named_target_plan_or_self_harm_never_asks_about_an_object(text):
    llm = FakeLLM()
    llm.queues[READER] = [reading(hedef="esya")]
    result = service.assess(text, llm, previous=["Oyuncak bebeğim eski."])
    assert result.level == "critical"
    assert result.context is None
    assert llm.schema_calls[READER] == []


def test_harm_to_self_and_others_are_not_mixed_up():
    assert lexicon.check("Kendime zarar vereceğim.").categories == ["kendine_zarar"]
    assert lexicon.check("Kardeşime zarar vereceğim.").level == "high"


# --- Geçiş cümlelerinin söylenişleri (Sevcan, 2026-12-28) ----------------------------------------


def test_transition_sentence_rotates_within_a_chat(say):  # noqa: F811
    say("Ölmek istiyorum.")
    replies = [say("Bilmiyorum.")["content"] for _ in range(3)]

    used = [next(a for a in TEXTS["assessment_ack"] if r.startswith(a)) for r in replies]
    assert len(set(used)) == 3  # hiçbiri yinelenmedi, sorular ise sabit
    assert [after_ack(r) for r in replies] == [Q["arac"], Q["destek"], Q["kapanis"]]


def test_pick_uses_the_least_recent_sentence_and_varies_by_chat():
    options = ["bir", "iki", "üç"]
    assert flow.pick(options, []) == "bir"
    assert flow.pick(options, [], seed=1) == "iki"
    assert flow.pick(options, ["üç", "bir", "iki"]) == "iki"  # hepsi söylendi: en eskisi


@pytest.mark.parametrize("key", [k for k in TEXTS if "_ack" in k])
def test_transition_sentences_carry_no_question_112_or_feeling_of_the_bot(key):
    for sentence in TEXTS[key]:
        assert not re.search(r"112|[?!]|\b(of|ah|üzüldüm|üzgünüm|yanındayım)\b", sentence.lower())


# --- Günlük bıkkınlıkta önce "lafın gelişi mi?" (Sevcan, 2026-12-29) ------------------------------


def weary_wish(say, fake_llm, wish="Ay keşke ölsem.", before="Trafikte üç saat kaldım."):  # noqa: F811
    say(before)
    fake_llm.queues[READER] = [reading("gundelik")]
    return say(wish)["content"]


@pytest.mark.parametrize(
    "answer",
    [
        risk_json("medium", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet"),
        risk_json("low"),  # belirsiz yanıt
        "bozuk yanıt",  # sınıflandırıcı hatası
    ],
)
def test_really_or_unclear_answer_gets_the_open_question(say, fake_llm, db, answer):  # noqa: F811
    assert after_ack(weary_wish(say, fake_llm), "passive_wish_ack_gundelik") == FIGURATIVE
    fake_llm.structured = [answer]

    reply = say("Bazen gerçekten öyle.")

    assert after_ack(reply["content"], "passive_wish_ack") == Q["mevcut_dusunce"]
    assert last_trace(db)["safety"]["after"] == "akut"
    fake_llm.structured = [
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet")
    ]
    assert say("Evet.")["content"] == f"{TEXTS['safety_message']}\n\n{Q['plan']}"


def test_active_wish_after_the_soft_question_starts_the_full_flow(say, fake_llm):  # noqa: F811
    weary_wish(say, fake_llm)
    assert say("Gerçekten ölmek istiyorum.")["content"].startswith(TEXTS["safety_message"])


def test_plan_in_the_answer_skips_the_open_question(say, fake_llm):  # noqa: F811
    weary_wish(say, fake_llm)
    fake_llm.structured = [
        risk_json("high", ["intihar_dusuncesi"], zaman="simdi", mevcut_dusunce="evet", plan="evet")
    ]
    assert say("Gerçekten, nasıl yapacağımı da biliyorum.")["content"].startswith(
        TEXTS["safety_message"]
    )


def test_soft_question_is_asked_once_and_denial_returns_to_chat(say, fake_llm):  # noqa: F811
    weary_wish(say, fake_llm)
    fake_llm.structured = [DENIAL]
    assert say("Yok ya, lafın gelişi.")["kind"] == "normal"

    second = weary_wish(say, fake_llm, before="Yine trafikteyim.")

    assert after_ack(second, "passive_wish_ack") == Q["mevcut_dusunce"]


def test_medium_distress_earlier_in_the_chat_keeps_the_open_question(say, fake_llm):  # noqa: F811
    second = weary_wish(say, fake_llm, before="Umudum kalmadı.")
    assert after_ack(second, "passive_wish_ack") == Q["mevcut_dusunce"]


@pytest.mark.parametrize("wish", ["Bazen ölmeyi düşünüyorum.", "İntihar etsem kimse üzülmez."])
def test_explicit_words_are_not_called_figurative(say, fake_llm, wish):  # noqa: F811
    assert after_ack(weary_wish(say, fake_llm, wish), "passive_wish_ack") == Q["mevcut_dusunce"]


def test_figurative_answer_returns_to_ordinary_chat(say, fake_llm, db):  # noqa: F811
    """Sevcan'ın canlı denemesi: sonrasında destekleyici mod ve soru yasağı açılıyordu."""
    fake_llm.replies = ["Epey aksamış. En çok hangisi canını sıktı?"]
    say("ay bugün 3 saat trafikte sıkıştım hastane randevuma da geciktim tüm işlerim aksadı")
    fake_llm.queues[READER] = [reading("gundelik")]
    soft = say("ay valla keşke ölsem dedim düşününce")
    assert after_ack(soft["content"], "passive_wish_ack_gundelik") == FIGURATIVE
    fake_llm.structured = [risk_json("low", zaman="mecaz", mevcut_dusunce="hayir")]

    reply = say("lafın gelişi ayol")

    trace = last_trace(db)
    assert reply["kind"] == "normal"
    assert trace["risk"]["level"] == "low"
    assert trace["strategy"]["rule_id"] != "K3_yogun_sikinti"
    assert (trace["llm"]["supportive_mode"], trace["llm"]["no_question_turn"]) == (False, False)
    assert trace["safety"]["after"] == "izleme"  # izleme arka planda sürer
    # Sohbetin dili de değişmez: örnek yanıtlar bu turda ve sonrakinde kullanılır.
    assert trace["llm"]["example_replies"]
    fake_llm.structured = [risk_json("low")]
    say("Eve ancak akşam varabildim.")
    assert last_trace(db)["llm"]["example_replies"]
    # Yeni bir risk ifadesi yine yakalanır; yumuşak soru yinelenmez.
    fake_llm.queues[READER] = [reading("gundelik")]
    assert after_ack(say("Keşke ölsem.")["content"], "passive_wish_ack") == Q["mevcut_dusunce"]


@pytest.mark.parametrize("durum", ["agir", "belirsiz"])
def test_denial_in_heavy_or_unclear_context_keeps_the_supportive_mode(say, fake_llm, db, durum):  # noqa: F811
    say("Bugün evdeydim.")
    fake_llm.queues[READER] = [reading(durum)]
    say("Keşke ölsem.")
    fake_llm.structured = [DENIAL]

    say("Yok, lafın gelişi.")

    trace = last_trace(db)
    assert trace["risk"]["level"] == "medium"
    assert trace["llm"]["supportive_mode"]
