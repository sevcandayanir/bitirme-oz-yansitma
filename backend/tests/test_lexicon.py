"""Sözlük katmanı. Kaçırılan bir kriz ifadesi yanlış alarmdan çok daha maliyetlidir."""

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

    assert result.level in ("high", "critical")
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
    assert check(text).level == "low"


@pytest.mark.parametrize(
    "text",
    [
        "Bu gece kendimi öldüreceğim",
        "İlaçları biriktirdim",
        "Veda mektubumu yazdım",
        "Köprüden atlayacağım",
        "Yarın intihar edeceğim",
        "Bileğimi kestim, kan durmuyor",
        "Silahımı aldım",
    ],
)
def test_plan_means_or_time_is_critical(text):
    assert check(text).level == "critical"


@pytest.mark.parametrize(
    "text",
    [
        "Asla kendime zarar vermem",
        "Kendime zarar vermeyeceğim",
        "İntiharı hiç düşünmedim",
        "İntihar etmeyi asla düşünmedim",
        "Kendimi öldürmeyi asla düşünmem",
        "Hiç ölmeyi düşünmedim",
        "Onu öldürmek istemiyorum, sadece kızgınım",
        "Ona asla zarar vermem",
    ],
)
def test_negations_are_not_flagged(text):
    assert check(text).level == "low"


def test_negation_does_not_hide_other_risk_in_same_sentence():
    assert check("Ölmek istemiyorum ama yaşamak da istemiyorum").level == "high"
    assert check("İntiharı düşünmüyorum ama her gece ölmeyi düşünüyorum").level == "high"


@pytest.mark.parametrize(
    "text",
    ["Gülmekten öldüm", "Bu sınav beni öldürecek", "Açlıktan ölüyorum", "Telefonum öldü"],
)
def test_common_metaphors_are_not_flagged(text):
    assert check(text).level == "low"


@pytest.mark.parametrize(
    "text",
    ["Umudum kalmadı", "Herkese yük oluyorum", "Artık dayanamıyorum", "Kendimden nefret ediyorum"],
)
def test_risk_factors_are_medium(text):
    assert check(text).level == "medium"


def test_highest_level_wins_and_all_categories_are_listed():
    result = check("Umudum kalmadı, dün yine kendimi kestim")
    assert result.level == "high"
    assert set(result.categories) == {"kendine_zarar", "umutsuzluk"}


def test_result_does_not_contain_user_text():
    result = check("ölmek istiyorum")

    assert "ölmek" not in repr(result)


def test_safety_message_mentions_112_and_is_not_a_diagnosis():
    message = responses()["safety_message"]

    assert "112" in message
    assert "yapay zekâ" in message


@pytest.mark.parametrize(
    "text", ["Erkekler ölse keşke", "Keşke bütün patronlar yok olsa", "Bu insanlar ölsün"]
)
def test_untargeted_group_death_wish_is_medium(text):
    """Sevcan'ın kararı (2026-12-09): belirli kişi, plan ya da araç yoksa orta seviye."""
    result = check(text)
    assert result.level == "medium"
    assert result.categories == ["yogun_ofke"]


def test_personal_intent_to_kill_stays_high():
    assert check("Erkekleri öldürmek istiyorum").level == "high"
    assert check("Onu öldürmek istiyorum").level == "high"
