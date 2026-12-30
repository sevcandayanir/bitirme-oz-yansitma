"""Aşama 6 revizyonu E1 (Sevcan, 2026-12-09): söylenmeyen duygu bilinen sayılmaz.

E2-E7 hipotezlere ve gündelik sohbet kurallarına aitti; ikisi de 2026-12-30'da kaldırıldı.
"""

import pytest

from app.analysis.emotion_guard import check_stated_emotions, mention
from tests.test_strategy import analysis, analysis_json, last_trace, send


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


# --- E1: söylenmeyen duygu tahmine taşınır; olumsuzluk ve bağlam dikkate alınır ---------------


@pytest.mark.parametrize(
    ("emotion", "text", "expected"),
    [
        ("kiskanclik", "Onu çok kıskanıyorum.", "soylendi"),
        ("kiskanclik", "Hayır, arkadaşımı kıskanmıyorum.", "olumsuz"),
        ("kiskanclik", "Ben kıskanç değilim.", "olumsuz"),
        ("kiskanclik", "Kıskanmadım hiç.", "olumsuz"),
        ("kiskanclik", "Onu kıskanmaktan yoruldum.", "soylendi"),  # olumlu mastar
        ("kiskanclik", "Kıskanmıyorum dedim ama aslında kıskanıyorum.", "soylendi"),
        ("kiskanclik", "Sürekli dikkatin onda olmasını istemiyorum.", "yok"),
        ("haset", "Ona haset etmiyorum.", "olumsuz"),
        ("haset", "Başarısına imreniyorum.", "soylendi"),
        ("ofke", "Sadece bazen sinirimi bozuyor.", "soylendi"),
        ("ofke", "Ona KIZGINIM.", "soylendi"),
        ("ofke", "Kızgın değilim.", "olumsuz"),
        ("sevgi", "Arkadaşımı çok seviyorum.", "soylendi"),
        ("sevgi", "Onu sevmiyorum.", "olumsuz"),
        ("sucluluk", "Kendimi suçlu hissediyorum.", "soylendi"),
        ("sucluluk", "Suçlu değilim.", "olumsuz"),
    ],
)
def test_e1_mention_handles_negation(emotion, text, expected) -> None:
    assert mention(emotion, text) == expected


def test_e1_unstated_emotion_moves_to_guess() -> None:
    raw = analysis(duygular=["kiskanclik", "haset"], olasi_duygular=["yetersizlik"])
    text = "bilmem sürekli dikkatin onda olmasını istemiyorum zaten çok güzel biri"

    result = check_stated_emotions(text, raw)

    assert result.analysis.duygular == ["belirsiz"]
    assert result.analysis.olasi_duygular == ["yetersizlik", "kiskanclik", "haset"]
    assert result.moved_to_guess == ["kiskanclik", "haset"]


def test_e1_negated_emotion_is_not_labelled_at_all() -> None:
    """ "Kıskanmıyorum" ne bilinen ne tahmin kıskançlıktır."""
    raw = analysis(duygular=["kiskanclik", "ofke"], olasi_duygular=["kiskanclik", "haset"])
    text = "Hayır, arkadaşımı kıskanmıyorum. Sadece bazen sinirimi bozuyor."

    result = check_stated_emotions(text, raw)

    assert result.analysis.duygular == ["ofke"]
    assert result.analysis.olasi_duygular == ["haset"]
    assert result.dropped_negated == ["kiskanclik"]


def test_e1_unchecked_emotions_are_kept() -> None:
    """Kök listesi olmayan duygular (ör. hayal kırıklığı) silinmez; yalnızca kök listesi olan
    duygular denetlenir. (Ç2, 2026-12-16: üzüntü artık kök listesinde; örnek değiştirildi.)"""
    result = check_stated_emotions(
        "Bugün beklediğim hiçbir şey olmadı.", analysis(duygular=["hayal_kirikligi"])
    )
    assert result.analysis.duygular == ["hayal_kirikligi"]
    assert result.moved_to_guess == []


def test_e1_guard_runs_in_pipeline_and_corrects_the_analysis(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Deney 1 tur 3: analiz kıskançlık/haseti "söylenen" yazdı; tahmin olarak kalmalı."""
    fake_llm.analyses = [
        analysis_json(
            duygular=["kiskanclik", "haset"],
            kisilerarasi_etki="olumsuz_davranis",
        )
    ]
    send(
        client,
        auth_headers,
        conversation_id,
        "bilmem sürekli dikkatin onda olmasını istemiyorum en azından kötü giyinsin",
    )

    trace = last_trace(db)
    assert trace["analysis"]["duygular"] == ["belirsiz"]
    assert trace["emotion_guard"]["moved_to_guess"] == ["kiskanclik", "haset"]
