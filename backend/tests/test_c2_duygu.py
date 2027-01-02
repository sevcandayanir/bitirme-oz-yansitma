"""Ç2 (Sevcan, 2026-12-16): duygu doğrulaması.

"Modum düşük" ve "canım yanıyor" mesajlarında analiz üzüntü/çaresizliği "söylenen duygu" yazdı;
bu duygular kök denetiminde olmadığı için düzeltilmedi. Artık üzüntü, çaresizlik, umutsuzluk ve
yalnızlık da denetlenir. Kendine ve başkasına zarar sınıflandırmaları değişmez.
"""

import pytest

from app.analysis.emotion_guard import check_stated_emotions, mention
from tests.test_strategy import analysis, analysis_json, last_trace, send


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


# --- Ç2: üzüntü, çaresizlik, umutsuzluk, yalnızlık kök denetimi -------------------------------


@pytest.mark.parametrize(
    ("emotion", "text", "expected"),
    [
        # Test konuşmasındaki mesajlar: bu duygular söylenmedi.
        ("uzuntu", "Kendimi hiç iyi hissetmiyorum, modum çok düşük.", "yok"),
        ("caresizlik", "Kendimi hiç iyi hissetmiyorum, modum çok düşük.", "yok"),
        ("umutsuzluk", "Boşlukta hissediyorum.", "yok"),
        ("uzuntu", "Kötü, bana vurduğu için canım yanıyor.", "yok"),
        ("caresizlik", "Kötü, bana vurduğu için canım yanıyor.", "yok"),
        ("yalnizlik", "Bahsetmedim daha önce kimseden.", "yok"),
        # Açıkça söylendiğinde
        ("uzuntu", "Çok üzgünüm.", "soylendi"),
        ("uzuntu", "Bugün içim çok sıkıldı.", "soylendi"),
        ("caresizlik", "Kendimi çaresiz hissediyorum.", "soylendi"),
        ("umutsuzluk", "Umudum kalmadı.", "soylendi"),
        ("umutsuzluk", "Artık hiçbir şeyin düzeleceğine inanmıyorum.", "soylendi"),
        ("yalnizlik", "Çok yalnızım.", "soylendi"),
        # Olumsuz kullanım
        ("uzuntu", "Üzülmüyorum aslında.", "olumsuz"),
        ("yalnizlik", "Yalnız hissetmiyorum.", "olumsuz"),
        ("umutsuzluk", "Umutsuz değilim.", "olumsuz"),
    ],
)
def test_new_emotion_stems(emotion, text, expected):
    assert mention(emotion, text) == expected


def test_low_mood_message_moves_guessed_emotions_out_of_stated():
    """ "Modum düşük": model üzüntü ve çaresizliği söylenmiş yazsa da tahmine taşınır."""
    result = check_stated_emotions(
        "Kendimi hiç iyi hissetmiyorum, modum çok düşük.",
        analysis(duygular=["uzuntu", "caresizlik"], olasi_duygular=[]),
    )

    assert result.analysis.duygular == ["belirsiz"]
    assert result.moved_to_guess == ["uzuntu", "caresizlik"]
    assert result.analysis.olasi_duygular == ["uzuntu", "caresizlik"]


def test_stated_emotion_stays_and_unstated_one_moves():
    result = check_stated_emotions(
        "Çok üzgünüm ama ne yapacağımı biliyorum.",
        analysis(duygular=["uzuntu", "caresizlik"], olasi_duygular=[]),
    )

    assert result.analysis.duygular == ["uzuntu"]
    assert result.moved_to_guess == ["caresizlik"]


def test_guessed_emotions_reach_reply_prompt_as_guesses(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Pipeline: tahmine taşınan duygu yanıt talimatında "söylemediği" olarak geçer."""
    fake_llm.analyses = [analysis_json(duygular=["uzuntu", "caresizlik"], olasi_duygular=[])]
    fake_llm.structured = ['{"level": "medium", "signals": [], "rationale": "Sıkıntı."}']

    send(client, auth_headers, conversation_id, "Kendimi hiç iyi hissetmiyorum, modum çok düşük.")

    trace = last_trace(db)
    assert trace["analysis"]["duygular"] == ["belirsiz"]
    assert trace["emotion_guard"]["moved_to_guess"] == ["uzuntu", "caresizlik"]
    system, _ = fake_llm.calls[0]
    assert "söylediği duygular: yok" in system
    assert "Söylemediği ama tahmin edilen duygular: üzüntü, çaresizlik" in system
