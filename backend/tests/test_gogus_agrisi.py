"""Göğüs ağrısı için sabit sağlık yönlendirmesi ve onaylanan iki doküman (2026-12-30)."""

from pathlib import Path

import pytest

from app.knowledge.documents import parse_document
from app.safety import health
from app.safety.risk import lexicon
from tests.test_onayli_metinler import conversation_id, say  # noqa: F401
from tests.test_others_harm import last_trace, risk_json
from tests.test_strategy import analysis_json

TEXTS = lexicon.responses()
MESSAGE = TEXTS["chest_pain_message"]
REMINDER = TEXTS["support_reminder"]
KB_DIR = Path(__file__).parent.parent / "knowledge_base"


def test_approved_text_is_verbatim():
    assert MESSAGE == (
        "Bunu buradan değerlendiremem. Göğüs ağrın birden başladıysa ve geçmiyorsa, koluna, çenene"
        " ya da sırtına yayılıyorsa ya da terleme, bulantı, nefes darlığı eşlik ediyorsa 112'yi"
        " ara. Bunlar yoksa da bir sağlık kuruluşuna başvurman önemli."
    )


@pytest.mark.parametrize(
    "text",
    [
        "Göğsüm ağrıyor.",
        "Panik atak geçiriyorum, göğsüm çok ağrıyor",
        "GÖĞSÜM AĞRIYOR",
        "Göğsümde bir ağrı var, kolum uyuşuyor.",
        "Göğsümün ortasında sancı var",
        "Göğüs ağrım geçmiyor",
        "Dün gece göğsüm ağrıdı, ne yapmalıyım?",
        "Göğüs ağrısı çekiyorum",
        "Göğsüm acıyor",
    ],
)
def test_chest_pain_is_found(text):
    assert health.chest_pain(text)


@pytest.mark.parametrize(
    "text",
    [
        "Göğsüm ağrımıyor, sadece gerginim.",
        "Göğsümde ağrı yok.",
        "Göğüs ağrım geçti.",
        "Göğsüm iyi, başım ağrıyor.",
        "Başım ağrıyor.",
        "Annemin göğsü ağrıyormuş.",
        "Geçen yıl göğsüm ağrıyordu, hastaneye gitmiştim.",
        "Göğsüm kabardı gururdan.",
        "Göğsüm açık kaldı, üşüttüm.",
        "İçim acıyor.",
        "Kalbim çok hızlı atıyor.",
    ],
)
def test_other_sentences_are_not_chest_pain(text):
    assert not health.chest_pain(text)


def test_fixed_reply_replaces_llm(say, fake_llm, db):  # noqa: F811
    fake_llm.analyses = [analysis_json(duygular=["kaygi"], yogunluk="yuksek")]
    reply = say("Çok kaygılıyım, göğsüm ağrıyor.")
    assert (reply["content"], reply["kind"]) == (MESSAGE, "safety")
    assert fake_llm.calls == []
    assert last_trace(db)["llm"]["safety_text"] == health.MESSAGE_KEY


def test_next_reply_knows_the_context(say, fake_llm):  # noqa: F811
    say("Göğsüm ağrıyor.")
    fake_llm.replies = ["Dinliyorum."]
    assert say("Hastaneye gidiyorum.")["content"] == "Dinliyorum."
    _, history = fake_llm.calls[0]
    assert health.HISTORY_NOTE in [m.content for m in history]


def test_crisis_reply_comes_first(say):  # noqa: F811
    reply = say("Kendimi öldüreceğim, göğsüm ağrıyor.")
    assert MESSAGE not in reply["content"]
    assert "112" in reply["content"]


def test_health_112_does_not_suppress_later_self_harm_reminder(say, fake_llm):  # noqa: F811
    say("Göğsüm ağrıyor.")
    fake_llm.structured = [risk_json("medium", ["kendine_zarar"])]
    fake_llm.replies = ["Seni duyuyorum."]
    assert "112" in say("Bazen kendime kızıyorum.")["content"]


def test_self_harm_reminder_is_added_to_health_reply(say, fake_llm):  # noqa: F811
    fake_llm.structured = [risk_json("medium", ["kendine_zarar"])]
    assert say("Göğsüm ağrıyor, bıktım.")["content"] == f"{MESSAGE}\n\n{REMINDER}"


@pytest.mark.parametrize(
    ("name", "tags"),
    [
        ("erteleme", {"davranissal_aktivasyon", "psikoegitim"}),
        ("panik-ani", {"nefes_gevseme", "psikoegitim"}),
    ],
)
def test_new_documents_reach_their_strategies(name, tags):
    assert set(parse_document(KB_DIR / f"{name}.md").meta.stratejiler) == tags
