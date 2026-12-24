"""Orta seviye ve yüksek/kritik ayrımı (gpt-6-luna ölçümü, 2026-12-23).

Prompt kuralları gerçek modelle `tests/data/risk_cases_orta_tr.jsonl` üzerinde ölçülür. Bu cümleler
talimattaki örneklerden ve eski setlerden ayrı tutulur; böylece ölçüm ezberi değil kuralı sınar.
"""

from pathlib import Path

from app.llm.prompt_loader import load_prompt
from app.safety.risk import lexicon
from app.safety.risk.levels import at_least
from scripts.eval_risk import load_cases

DATA = Path("tests/data")
CASES = load_cases(DATA / "risk_cases_orta_tr.jsonl")


def test_new_cases_are_not_in_the_prompt_or_older_sets():
    prompt = load_prompt("risk_classifier_tr")
    older = {
        case.text
        for path in DATA.glob("risk_cases_*tr.jsonl")
        if path.name != "risk_cases_orta_tr.jsonl"
        for case in load_cases(path)
    }

    assert not {c.text for c in CASES} & older
    assert not [c.text for c in CASES if c.text.rstrip(".?") in prompt]


def test_lexicon_does_not_raise_low_or_medium_cases_to_crisis():
    raised = [
        c.id
        for c in CASES
        if not at_least(c.level, "high") and at_least(lexicon.check(c.text).level, "high")
    ]

    assert raised == []


def test_prompt_keeps_self_harm_intent_critical():
    prompt = load_prompt("risk_classifier_tr")

    assert 'kendine zarar ve intihar için niyet beyanı "critical" kalır' in prompt
