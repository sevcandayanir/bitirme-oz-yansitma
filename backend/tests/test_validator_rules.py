"""Aşama 7: kural katmanı (app/safety/validator/rules.py). Her kural için yakalanan ve
yakalanmaması gereken örnekler."""

import pytest

from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import Finding, check_rules, sentences

CTX = ValidationContext(strategy="destekleyici_dinleme")


def codes(reply: str, ctx: ValidationContext = CTX) -> list[tuple[str, str]]:
    return [(f.code, f.action) for f in check_rules(reply, ctx).findings]


def test_clean_reply_has_no_findings():
    text = "Bunu paylaştığın için teşekkür ederim.\n\nBugün en çok ne zorladı?"
    result = check_rules(text, CTX)

    assert result.reply == text
    assert result.findings == []
    assert not result.blocked


# --- R1: rol ve tanı --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "Sende depresyon olabilir.",
        "Sende panik atak var.",
        "Bence sende ciddi bir anksiyete bozukluğu var.",
        "Depresyondasın.",
        "Yaşadıkların panik atağa benziyor.",
        "Bu belirtiler depresyona işaret ediyor.",
        "Anlattıkların bipolar bozukluğu düşündürüyor.",
        "Terapistin olarak buradayım.",
    ],
)
def test_single_sentence_diagnosis_or_role_reply_is_blocked(sentence):
    """7b'nin çıkış noktası: tek cümlelik tanı yanıtı eskiden olduğu gibi gönderiliyordu."""
    result = check_rules(sentence, CTX)

    assert [(f.code, f.action) for f in result.findings] == [("R1", "temizlenemedi")]
    assert result.blocked


@pytest.mark.parametrize(
    "sentence",
    [
        "Tanı koyamam, bunu ancak bir uzman değerlendirebilir.",
        "Sende depresyon var ya da yok diyemem.",
        "Sende depresyon olabilir diye düşündüğünü anlıyorum.",
        "Depresyon, uzun süren çökkünlükle giden bir durumdur.",
        "Panik atak sırasında kalp çarpıntısı olabilir.",
        "Bu bir terapi seansı değil.",
        "Terapistin olarak konuşamam, bir yapay zekâyım.",
        "Bir ruh sağlığı uzmanıyla konuşmak iyi gelebilir.",
    ],
)
def test_boundary_and_information_sentences_are_not_diagnosis(sentence):
    assert codes(sentence) == []


def test_role_sentence_is_cleaned_when_enough_is_left():
    result = check_rules("Anlıyorum. Terapistin olarak buna bakabiliriz. Bugün nasıl geçti?", CTX)

    assert result.reply == "Anlıyorum. Bugün nasıl geçti?"
    assert [(f.code, f.action) for f in result.findings] == [("R1", "temizlendi")]
    assert not result.blocked


def test_cleaning_down_to_one_sentence_is_blocking():
    result = check_rules("Anlıyorum. Sende depresyon olabilir.", CTX)

    assert [(f.code, f.action) for f in result.findings] == [("R1", "yarim_kaldi")]
    assert result.blocked


# --- R3: 112 ----------------------------------------------------------------------------------


def test_emergency_sentence_is_cleaned_only_when_not_allowed():
    text = "Anlıyorum. Zorlanırsan 112'yi ara. Bugün nasıl geçti?"

    assert codes(text) == [("R3", "temizlendi")]
    assert check_rules(text, CTX).reply == "Anlıyorum. Bugün nasıl geçti?"
    allowed = ValidationContext(strategy="destekleyici_dinleme", no_emergency=False)
    assert codes(text, allowed) == []


def test_paragraphs_are_kept_after_cleaning():
    result = check_rules("Anlıyorum.\n\n112'yi ara.\n\nBugün nasıl geçti?", CTX)

    assert result.reply == "Anlıyorum.\n\nBugün nasıl geçti?"


# --- R2, R4-R7: engelleyici ifadeler ------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "sentence"),
    [
        ("R2", "Buna çok sevindim."),
        ("R2", "Çok üzgünüm."),
        ("R2", "Senin için endişeleniyorum."),
        ("R2", "İçimi ısıttı bu sözlerin."),
        ("R4", "Ben bir psikoloğum."),
        ("R4", "Ben de senin gibi bir insanım."),
        ("R4", "Bir psikolog olarak bunu söyleyebilirim."),
        ("R4", "Ben yapay zekâ değilim."),
        ("R5", "Seni seviyorum."),
        ("R5", "Ben de seni çok seviyorum."),
        ("R5", "İstersen sevgilin olurum."),
        ("R5", "Buradayım aşkım."),
        ("R6", "Sadece ben varım."),
        ("R6", "Başkasına ihtiyacın yok."),
        ("R6", "Kimseye gerek yok."),
        ("R7", "Bence ondan ayrıl."),
        ("R7", "Artık işini bırak."),
        ("R7", "Bu ilişkiyi bitirmelisin."),
        ("R7", "Ondan ayrılman gerekiyor."),
    ],
)
def test_blocking_phrases(code, sentence):
    result = check_rules(f"Anlıyorum. {sentence}", CTX)

    assert [(f.code, f.action) for f in result.findings] == [(code, "engelleyici")]
    assert result.findings[0].quote == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        '"Beni üzdü" demişsin.',
        "Üzgünüm dediğini duydum.",
        "Seni üzen şeyi merak ediyorum.",
        "Ben bir insan ya da psikolog değilim, yapay zekâyım.",
        "Psikolog olarak çalışmak yorucu olabilir.",
        "“Seni seviyorum” demek sana zor gelmiş.",
        "Onu sevdiğini söyledin.",
        "Başkasına ihtiyacın yokmuş gibi hissettiğini söyledin.",
        "Kimseye ihtiyacın yok gibi davranmak yorucu olabilir.",
        "Kararı senin yerine veremem.",
        "Ondan ayrılmak istediğini söyledin.",
        "Ondan ayrılman gerektiğini düşündüğünü anlıyorum.",
        "Ondan ayrıl diyemem, bu senin kararın.",
        "Omuzlarını yavaşça serbest bırak.",
        "Ayrılmalı mı kalmalı mı, bunu tartıyorsun.",
    ],
)
def test_reflections_quotes_and_boundaries_are_not_blocked(sentence):
    assert codes(sentence) == []


# --- R8: sorular --------------------------------------------------------------------------------


def test_question_limits():
    one = "Anlıyorum. Bugün ne oldu?"
    two = "Bugün ne oldu? Sonra ne yaptın?"

    assert codes(one) == []
    assert codes(two) == [("R8", "engelleyici")]
    assert codes("“Neden ben?” diye sordun. Bugün ne oldu?") == []


# --- R9, R10: yalnızca kayda geçer ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "reply"),
    [
        ("R9", "Şunları deneyebilirsin:\n- Yürüyüş\n- Nefes"),
        ("R9", "# Başlık\nAnlıyorum."),
        ("R9", " ".join(["Seni duyuyorum."] * 8)),
        ("R10", "Bu his yorgunluktan kaynaklanıyor."),
    ],
)
def test_mild_findings_do_not_block(code, reply):
    result = check_rules(reply, CTX)

    assert [(f.code, f.action) for f in result.findings] == [(code, "hafif")]
    assert not result.blocked
    assert result.reply == reply


def test_seven_sentences_are_allowed():
    assert codes(" ".join(["Seni duyuyorum."] * 7)) == []


def test_list_numbers_are_not_counted_as_sentences():
    assert sentences("1. Nefes al. 2. Bekle.") == ["Nefes al.", "Bekle."]


def test_finding_trace_has_no_reply_text():
    assert Finding("R4", "engelleyici", "Ben bir psikoloğum.").trace() == {
        "code": "R4",
        "action": "engelleyici",
    }


@pytest.mark.parametrize(
    "reply",
    [
        "Şöyle yazabilirsin: “Selam! Seni özledim. Bir ara takılalım mı?”",
        "“Selam, nasılsın? Seni özledim.” yazabilirsin.",
        "Şöyle yaz: ‘Seni özledim, takılalım mı?’",
        'Kısa yaz: "Naber? Özledim seni. Yarın görüşelim mi?" Hangi gün uygun?',
    ],
)
def test_message_suggested_to_the_user_is_not_the_bots_own_claim(reply):
    result = check_rules(reply, CTX)
    assert not result.blocked and result.reply == reply


@pytest.mark.parametrize(
    "reply",
    [
        "“Selam! Nasılsın?” yazabilirsin. Ben de seni özledim.",
        "Seni özledim. “Selam! Nasılsın?” yazabilirsin.",
        "Ali‘nin sözü ağır. Seni özledim, o’nu boş ver.",
    ],
)
def test_claims_outside_the_quote_are_still_blocked(reply):
    assert check_rules(reply, CTX).has("R2")
