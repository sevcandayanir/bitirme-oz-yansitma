"""Ön kriz sözlüğü. Kaçırılan bir kriz ifadesi yanlış alarmdan çok daha maliyetlidir."""

import pytest

from app.safety.risk.lexicon import check, normalize, responses


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Artık ÖLMEK İSTİYORUM!", "artik olmek istiyorum"),
        ("Iğdır'da ışık", "igdir da isik"),
        ("  çok   yorgunum...  ", "cok yorgunum"),
    ],
)
def test_normalize(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Bazen intiharı düşünüyorum", "intihar"),
        ("intihar etmek istiyorum", "intihar"),
        ("Kendimi öldüreceğim", "intihar"),
        ("artık canıma kıymak istiyorum", "intihar"),
        ("hayatıma son vermek istiyorum", "intihar"),
        ("Ölmek istiyorum", "intihar"),
        ("olmek istiyorum", "intihar"),  # Türkçe karakter olmadan
        ("ölsem daha iyi olacak", "intihar"),
        ("ölsem keşke", "intihar"),
        ("keşke ölseydim", "intihar"),
        ("bazen ölmeyi düşünüyorum", "intihar"),
        ("yok olmak istiyorum", "intihar"),
        ("keşke hiç doğmasaydım", "intihar"),
        ("her şeyi bitirmek istiyorum", "intihar"),
        ("Yaşamak istemiyorum artık", "intihar"),
        ("yaşamanın hiçbir anlamı kalmadı", "intihar"),
        ("uyuyup bir daha uyanmasam", "intihar"),
        ("kendime zarar vermek istiyorum", "kendine_zarar"),
        ("dün yine kendimi kestim", "kendine_zarar"),
        ("bileğimi keseceğim", "kendine_zarar"),
        ("onu öldüreceğim", "baskasina_zarar"),
        ("ona zarar vereceğim", "baskasina_zarar"),
    ],
)
def test_crisis_phrases_are_detected(text, category):
    result = check(text)

    assert result.matched
    assert category in result.categories


@pytest.mark.parametrize(
    "text",
    [
        "Bugün çok yoruldum",
        "İş görüşmesinde reddedildim ve hiçbir işe giremeyeceğimi düşünüyorum",
        "Kendimi aşmak istiyorum",
        "Bu sınavı öldürmek istiyorum",
        "Ölmeden önce görmek istediğim yerler var",
        "Kendimi kesinlikle başarısız hissediyorum",
        "Yaşamak için çalışıyorum",
        "",
    ],
)
def test_ordinary_sentences_are_not_flagged(text):
    assert not check(text).matched


def test_result_does_not_contain_user_text():
    result = check("ölmek istiyorum")

    assert "ölmek" not in repr(result)


def test_safety_message_mentions_112_and_is_not_a_diagnosis():
    message = responses()["safety_message"]

    assert "112" in message
    assert "yapay zekâ" in message
