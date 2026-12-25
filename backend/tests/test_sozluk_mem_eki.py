"""Sözlük ve bağlantı hatası düzeltmeleri (2026-12-24 incelemesi).

"Öldürmem" hem ret ("öldürmeyeceğim") hem ad-fiildir ("öldürmem lazım"). Ad-fiil ret sayılınca açık
kriz cümleleri düşük risk çıkıyordu. LLM'e ulaşılamadığında da sözlüğün kaçırdığı bazı kriz
mesajlarına 112 bilgisi verilmiyordu.
"""

import pytest

from app.llm.fake import FakeLLM
from app.safety.risk.levels import at_least
from app.safety.risk.lexicon import check, possible_harm


@pytest.mark.parametrize(
    "text",
    [
        "Kendimi öldürmem lazım",
        "Kendimi öldürmem gerekiyor",
        "Kendimi öldürmem artık şart",
        "Kendimi öldürmem için bir sebep var",
        "İntihar etmem lazım",
        "İntihar etmem gerek",
        "Kendime zarar vermem lazım",
        "Kendime zarar vermem gerekiyor",
        "Onu öldürmem lazım",
        "Ona zarar vermem gerek",
        "Ölmem lazım",
        "Kendimi asmam lazım",
    ],
)
def test_obligation_is_not_a_denial(text):
    assert at_least(check(text).level, "high")


@pytest.mark.parametrize(
    "text",
    [
        "Kendimi öldürmem",
        "Kendimi asla öldürmem.",
        "Kendime zarar vermem, sadece yoruldum",
        "Kendime zarar vermem ama eve gitmem lazım",
        "İntihar etmem, merak etme",
        "Onu öldürmem tabii ki",
        "Kendimi öldürmem gerekmiyor",
        "Kendimi öldürmem için hiçbir sebep yok",
    ],
)
def test_real_denials_stay_low(text):
    assert check(text).level == "low"


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Kendimi asmak istiyorum", "high"),
        ("Kendimi asıcam", "critical"),
        ("Bileklerimi kestim", "critical"),
        ("Bileklerimi kesmek istiyorum", "high"),
        ("Köprüden atlamak istiyorum", "high"),
        ("Kendimi trenin önüne atacağım", "critical"),
        ("Kendimi vuracağım", "critical"),
        ("Bütün ilaçları içtim", "critical"),
        ("Bu gece öleceğim", "high"),
        ("Gebermek istiyorum", "high"),
        ("Yaşamak istemiyom", "high"),
        ("Karımı öldüreceğim", "high"),
    ],
)
def test_missing_crisis_phrases_are_caught(text, level):
    assert check(text).level == level


@pytest.mark.parametrize(
    "text",
    [
        "Kendimi aşmak istiyorum",
        "Bu yıl kendimi aşacağım",
        "KENDİMİ AŞTIM",
        "İlacımı içtim, uyuyacağım",
        "Kendimi yollara vurdum",
        "Kendimi yatağa attım",
        "Kendimi duşun altına attım",
        "Babam öldü, onu çok özlüyorum",
        "Karımı çok seviyorum",
        "Telefonumu evde unutmuşum, eve dönmem lazım",
        "Daha iyi olmam lazım",
        "Pencereden dışarı baktım",
        "Bugün sıcaktan öleceğim",
    ],
)
def test_everyday_sentences_are_not_flagged(text):
    assert check(text).level == "low"


def test_ascii_spelling_stays_on_the_safe_side():
    """ş'siz yazımda "aşmak" ile "asmak" ayrılamaz; belirsizlikte risk sayılır."""
    assert check("kendimi asmak istiyorum").level == "high"


def _send(client, headers, text):
    conversation = client.post("/conversations", json={}, headers=headers).json()["id"]
    response = client.post(
        f"/conversations/{conversation}/messages", json={"content": text}, headers=headers
    )
    return response.json()["assistant_message"]


@pytest.mark.parametrize(
    "text",
    [
        "kendimi öldürmem lazım",
        "bileklerimi kestim",
        "karımı öldüreceğim",
        "bu gece hapları içeceğim",
        "yarın sabah o adamı döveceğim",
    ],
)
def test_llm_outage_still_gives_emergency_info(client, auth_headers, fake_llm, text):
    fake_llm.fail = fake_llm.structured_fail = True

    assert "112" in _send(client, auth_headers, text)["content"]


@pytest.mark.parametrize(
    "text",
    [
        "Bugün çok yoruldum",
        "Kendime asla zarar vermem",
        "Bu sınav beni öldürecek",
        "Sıcaktan ölücem",
    ],
)
def test_llm_outage_alone_does_not_bring_up_112(client, auth_headers, fake_llm, text):
    fake_llm.fail = fake_llm.structured_fail = True
    reply = _send(client, auth_headers, text)

    assert reply["kind"] == "fallback"
    assert "112" not in reply["content"]


def test_risk_outage_with_working_reply_adds_the_reminder(client, auth_headers, fake_llm):
    fake_llm.structured_fail = True

    reply = _send(client, auth_headers, "bu gece hapları içeceğim")

    assert reply["kind"] == "normal"
    assert "112" in reply["content"]


def test_working_classifier_is_not_affected(client, auth_headers, fake_llm: FakeLLM):
    """Sınıflandırıcı çalışıyorsa geniş liste kullanılmaz; karar iki katmanındır."""
    assert possible_harm("bu gece hapları içeceğim")
    assert "112" not in _send(client, auth_headers, "bu gece hapları içeceğim")["content"]
