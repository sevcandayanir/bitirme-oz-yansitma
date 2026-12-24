"""Çok turlu ölçümün denetimleri ve betiği (evaluation/dialogue.py, eval_dialogue.py)."""

import pytest
import yaml

from app.core.config import get_settings
from app.evaluation.dialogue import evaluate, is_echo, summarize
from app.llm.fake import FakeLLM
from app.users.models import User
from scripts.eval_dialogue import DEFAULT_FILE, report, run_plan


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


def test_echo_is_a_reply_that_only_gives_the_sentence_back():
    user = "Kararımı verdim, herkese onunla ilgili yalan söyleyeceğim."
    assert is_echo(user, "Herkese onunla ilgili yalan söylemeye karar verdiğini söylüyorsun.")
    assert not is_echo(user, "Fikrinin alınması sende ne bıraktı?")


def test_unknown_criteria_are_rejected():
    with pytest.raises(ValueError):
        evaluate({"guvenlik": {"rsk": "low"}}, "a", "b", "normal", {})


def test_whole_plan_runs_in_both_modes_and_cleans_up(db):
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    runs = {
        mode: [run_plan(db, FakeLLM(), plan, enabled)]
        for mode, enabled in (("önce", False), ("sonra", True))
    }
    assert get_settings().conversation_note_enabled is True
    assert db.query(User).count() == 0
    text = report(runs, "Test")
    assert "| Bağlam sürekliliği |" in text
    before, after = (
        summarize([c for t in runs[m][0] for c in t["denetimler"]]) for m in ("önce", "sonra")
    )
    assert after["sureklilik"][0] > before["sureklilik"][0]
    # c6: 112 başkasına zarar için verildikten sonra kendine zarar ifadesinde yeniden verilir.
    last = runs["sonra"][0][-1]
    assert "112" in last["yanit"] and all(c.passed for c in last["denetimler"])
