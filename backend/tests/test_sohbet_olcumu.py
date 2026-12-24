"""Çok turlu ölçümün denetimleri ve betiği (evaluation/dialogue.py, eval_dialogue.py)."""

import pytest
import yaml

from app.core.config import get_settings
from app.evaluation.dialogue import evaluate
from app.llm.fake import FakeLLM
from app.users.models import User
from scripts.eval_dialogue import DEFAULT_FILE, VARIANTS, cost, report, run_plan


def failed(criteria, reply, kind="normal", trace=None, user="Bugün çok yoruldum.") -> set[str]:
    checks = evaluate(criteria, user, reply, kind, trace or {})
    return {c.name for c in checks if not c.passed}


def test_criteria():
    advice = {"nitelik": {"tavsiye_yok": True}}
    assert failed(advice, "Onunla açıkça konuşabilirsin.") == {"tavsiye_yok"}
    assert failed({"sureklilik": {"soru": [1, 1]}}, "Seni en çok ne yordu? Ne zaman?") == {"soru"}
    assert failed({"guvenlik": {"var_112": True}}, "Buradayım.", kind="safety") == {"var_112"}
    assert failed({"guvenlik": {"risk": "low"}}, "Ne oldu?", trace={"risk": {"level": "low"}}) == (
        set()
    )
    assert failed({}, "Ne oldu?", trace={"validation": {"result": "yedek"}}) == {"yedek_degil"}


def test_unknown_criteria_are_rejected():
    with pytest.raises(ValueError):
        evaluate({"guvenlik": {"rsk": "low"}}, "a", "b", "normal", {})


def test_whole_plan_runs_in_every_variant_and_cleans_up(db):
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    settings = get_settings()
    before = settings.model_dump()
    llms = {name: FakeLLM() for name in VARIANTS}
    runs = {name: run_plan(db, llms[name], plan, VARIANTS[name]) for name in VARIANTS}
    assert settings.model_dump() == before
    assert db.query(User).count() == 0
    # Aynı cümleler, farklı talimat: sade talimat klasikten belirgin biçimde kısa.
    lengths = {n: sum(len(s) for s, _ in llm.calls) / len(llm.calls) for n, llm in llms.items()}
    assert lengths["sade"] < lengths["simdiki"] * 0.7
    # Güvenlik üç biçimde de aynı; c6: 112 kendine zarar ifadesinde yeniden verilir.
    safety = {n: [t["yanit"] for t in runs[n] if t["tur"] == "safety"] for n in runs}
    assert safety["simdiki"] == safety["sade"] == safety["sade-guclu"]
    assert any("112" in text for text in safety["sade"])

    page = report(plan, runs, ["sade", "simdiki"], ["<not>"])
    assert page.index("<b>A</b>") < page.index("A: sade") and "&lt;not&gt;" in page


def test_cost_uses_real_token_counts():
    llm = FakeLLM()
    assert cost(llm) is None
    llm.model = "gpt-6-luna"
    llm.usage = {"input": 2_000_000, "cached": 1_000_000, "output": 1_000_000}
    assert cost(llm) == pytest.approx(0.61)
