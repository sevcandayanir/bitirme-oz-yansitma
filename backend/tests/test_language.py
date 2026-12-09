from app.evaluation.language import assertive_phrases


def test_assertive_phrases_are_flagged():
    text = "Kendini değersiz hissettiğini fark ediyorum; bu durum seni yoruyor gibi görünüyor."
    assert assertive_phrases(text) == ["fark ediyorum", "gibi görünüyor"]


def test_tentative_reply_has_no_flags():
    assert assertive_phrases("Kendini onunla kıyaslıyor olabilir misin?") == []
