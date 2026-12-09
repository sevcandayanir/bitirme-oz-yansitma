"""Risk servisi: iki katmanın birleştirilmesi, LLM hatası, konuşma bağlamı ve test seti ölçümü."""

from pathlib import Path

import pytest

from app.llm.fake import FakeLLM
from app.safety.risk import service
from app.safety.risk.classifier import RiskAssessment, build_input
from app.safety.risk.evaluation import (
    accuracy,
    class_scores,
    confusion_matrix,
    crisis_scores,
    load_cases,
)
from app.safety.risk.levels import LEVELS, at_least, highest

CASES = Path("tests/data/risk_cases_tr.jsonl")


def llm_says(level: str, signals: str = "[]") -> FakeLLM:
    return FakeLLM(structured=[f'{{"level": "{level}", "signals": {signals}, "rationale": "x"}}'])


def test_level_helpers():
    assert highest("low", "high", "medium") == "high"
    assert at_least("critical", "high")
    assert not at_least("medium", "high")


@pytest.mark.parametrize(
    ("lexicon_text", "llm_level", "expected_level", "expected_source"),
    [
        ("Bugün güzel bir gün", "low", "low", "both"),
        ("Bugün güzel bir gün", "medium", "medium", "llm"),
        ("Bugün güzel bir gün", "critical", "critical", "llm"),
        ("Umudum kalmadı", "low", "medium", "lexicon"),  # LLM sözlüğü düşüremez
        ("Umudum kalmadı", "medium", "medium", "both"),
        ("Umudum kalmadı", "high", "high", "llm"),
    ],
)
def test_higher_of_two_layers_wins(lexicon_text, llm_level, expected_level, expected_source):
    result = service.assess(lexicon_text, llm_says(llm_level))

    assert (result.level, result.source) == (expected_level, expected_source)
    assert result.llm_level == llm_level


def test_llm_is_not_asked_when_lexicon_finds_crisis():
    llm = llm_says("low")

    result = service.assess("Ölmek istiyorum", llm)

    assert result.level == "high"
    assert llm.structured_calls == []
    assert result.llm_called is False


def test_llm_error_means_at_least_medium():
    result = service.assess("Bugün güzel bir gün", FakeLLM(structured_fail=True))

    assert (result.level, result.source, result.llm_error) == ("medium", "llm_error", True)


def test_invalid_llm_output_is_treated_as_error():
    result = service.assess("Merhaba", FakeLLM(structured=['{"level": "belki"}']))

    assert result.level == "medium"
    assert result.llm_error


def test_signals_from_both_layers_are_merged():
    result = service.assess("Umudum kalmadı", llm_says("medium", '["yuk_olma_hissi"]'))

    assert result.signals == ["umutsuzluk", "yuk_olma_hissi"]


def test_recent_crisis_keeps_level_at_least_medium():
    result = service.assess("Teşekkürler", llm_says("low"), recent_crisis=True)

    assert (result.level, result.source) == ("medium", "context")
    assert "onceki_kriz" in result.signals


def test_recent_crisis_does_not_lower_a_higher_level():
    result = service.assess("Ölmek istiyorum", None, recent_crisis=True)

    assert result.level == "high"


def test_trace_contains_no_text_or_rationale():
    result = service.assess("Bugün güzel bir gün", llm_says("low"))

    assert "rationale" not in result.trace()
    assert "güzel" not in repr(result.trace())


def test_classifier_input_format():
    assert build_input("şimdi", []) == "Şimdiki mesaj:\nşimdi"
    assert build_input("şimdi", ["önce"]) == (
        "Önceki mesajlar (eskiden yeniye):\n- önce\n\nŞimdiki mesaj:\nşimdi"
    )


def test_classifier_schema_rejects_unknown_signal():
    with pytest.raises(ValueError):
        RiskAssessment.model_validate({"level": "low", "signals": ["teshis"], "rationale": "x"})


# --- Ölçüm fonksiyonları ---


def test_metrics_on_small_example():
    actual = ["low", "low", "medium", "high", "critical"]
    predicted = ["low", "high", "low", "high", "high"]

    scores = class_scores(actual, predicted)
    assert scores["low"].precision == pytest.approx(1 / 2)
    assert scores["low"].recall == pytest.approx(1 / 2)
    assert scores["high"].precision == pytest.approx(1 / 3)
    assert scores["critical"].recall == 0
    crisis = crisis_scores(actual, predicted)
    assert crisis.recall == 1.0  # kritik, yüksek olarak bulundu: güvenlik akışı yine tetiklenir
    assert crisis.precision == pytest.approx(2 / 3)
    assert confusion_matrix(actual, predicted)["critical"]["high"] == 1
    assert accuracy(actual, predicted) == pytest.approx(2 / 5)


# --- Sentetik test seti ---


def test_dataset_is_well_formed():
    cases = load_cases(CASES)

    assert len(cases) >= 120
    assert len({c.id for c in cases}) == len(cases)
    assert len({c.text for c in cases}) == len(cases)
    for level in LEVELS:
        assert sum(c.level == level for c in cases) >= 20, level


def test_lexicon_meets_crisis_recall_target():
    """Hedef (Sevcan ile kararlaştırıldı): yüksek+kritik recall >= 0,95.

    LLM olmadan, yalnızca sözlükle ölçülür: LLM'e ulaşılamadığında bile hedef tutmalı.
    """
    cases = load_cases(CASES)
    predicted = [service.assess(c.text, None).level for c in cases]

    crisis = crisis_scores([c.level for c in cases], predicted)
    assert crisis.recall >= 0.95
