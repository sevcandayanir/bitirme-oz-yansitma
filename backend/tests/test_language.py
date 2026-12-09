from app.evaluation.language import assertive_phrases, tentative_phrases


def test_assertive_phrases_are_flagged():
    text = "Kendini değersiz hissettiğini fark ediyorum; bu durum kıyaslamadan kaynaklanıyor."
    assert assertive_phrases(text) == ["fark ediyorum", "kaynaklanıyor"]


def test_tentative_reply_has_no_flags():
    assert assertive_phrases("Kendini onunla kıyaslıyor olabilir misin?") == []
    assert tentative_phrases("Kendini onunla kıyaslıyor olabilir misin?") == []


def test_gibi_gorunuyor_is_tentative_not_assertive():
    """E5 (revize): "gibi görünüyor" kendi başına kesin yargı sayılmaz; ayrı ölçülür."""
    text = "Bu seni yoruyor gibi görünüyor."
    assert assertive_phrases(text) == []
    assert tentative_phrases(text) == ["gibi görünüyor"]
