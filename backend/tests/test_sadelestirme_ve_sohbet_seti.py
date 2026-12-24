"""Yanıt talimatını sadeleştirme aşamaları ve sabit sohbet seti (Sevcan, 2026-12-24)."""

import json
import re

import pytest
import yaml

from app.analysis.emotion_guard import mention
from app.chat.models import Conversation
from app.evaluation.dialogue import count, evaluate
from app.evaluation.echo import is_echo
from app.llm.fake import NEUTRAL_ANALYSIS, FakeLLM
from app.llm.prompt_loader import load_prompt
from app.orchestrator import pipeline
from app.orchestrator.pipeline import handle_message
from app.orchestrator.reply_stages import STAGE_1, STAGE_2, STAGES, simplify
from app.strategy import selector
from app.users.models import User
from scripts.eval_dialogue import DEFAULT_FILE, cost, report, run_stage

REFLECT = re.compile(r"yansıt|özetle", re.IGNORECASE)
SOURCES = {
    "system_tr.md": lambda: load_prompt("system_tr"),
    "pipeline.py: emotion_instruction": lambda: pipeline.emotion_instruction(None),
    "pipeline.py: NO_QUESTION_INSTRUCTION": lambda: pipeline.NO_QUESTION_INSTRUCTION,
}


def source(name: str) -> str:
    if name in SOURCES:
        return SOURCES[name]()
    return selector.instructions(name.removesuffix(".md"))


@pytest.fixture
def conversation(db):
    user = User(nickname="asama_testi", password_hash="-")
    db.add(user)
    db.commit()
    created = Conversation(user_id=user.id)
    db.add(created)
    db.commit()
    return created


@pytest.mark.parametrize(("name", "old"), [(n, o) for n, o, _ in STAGE_1])
def test_stage_1_texts_exist_in_the_sources(name, old):
    assert old in source(name)


@pytest.mark.parametrize(("name", "old"), [(n, o) for n, o, _ in STAGE_2])
def test_stage_2_texts_exist_after_stage_1(name, old):
    assert old in simplify(source(name), 1)


def test_stage_0_changes_nothing_and_safety_templates_never_change():
    for name in {n for n, _, _ in STAGE_1}:
        assert simplify(source(name), 0) == source(name)
    for name in ("guvenli_dogrulama", "zarar_onleme", "sinir_yaniti"):
        text = selector.instructions(name)
        assert all(simplify(text, stage) == text for stage in STAGES)
    safety = load_prompt("system_tr").split("## Güvenlik")[1]
    assert safety in simplify(load_prompt("system_tr"), 2)


def test_stage_1_no_longer_asks_for_reflection_by_default():
    for name in ("pipeline.py: NO_QUESTION_INSTRUCTION", "destekleyici_dinleme.md"):
        assert REFLECT.search(source(name)) and not REFLECT.search(simplify(source(name), 1))


def test_question_after_a_question_is_a_ban_until_stage_2(db, conversation):
    def second_turn(stage):
        llm = FakeLLM(replies=["Ne oldu?", "Sonra ne yaptın?", "Sonra ne yaptın?"])
        handle_message(db, conversation, "Sunumum kötü geçti.", llm, reply_stage=stage)
        reply = handle_message(db, conversation, "Sesim titredi.", llm, reply_stage=stage)
        return reply.assistant_message.content, llm.calls[1][0]

    for stage in (0, 1):
        reply, system = second_turn(stage)
        assert reply != "Sonra ne yaptın?" and "Bu yanıtta soru sorma" in system
    reply, system = second_turn(2)
    assert reply == "Sonra ne yaptın?" and "Bu yanıtta soru sorma" not in system


def test_listening_mode_still_forbids_questions_in_stage_2(db, conversation):
    analysis = {**json.loads(NEUTRAL_ANALYSIS), "dinleme_tercihi": "yalnizca_dinlenmek"}
    llm = FakeLLM(replies=["Neden?", "Buradayım."], analyses=[json.dumps(analysis)])
    message = handle_message(db, conversation, "Sadece dinle.", llm, reply_stage=2)
    assert message.assistant_message.content == "Buradayım."
    assert "devam edebileceğini belirt" not in llm.calls[0][0]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sınıf arkadaşıma aşık oldum.", "soylendi"),
        ("Ona âşığım.", "soylendi"),
        ("Ona aşık değilim.", "olumsuz"),
        ("Durum çok karmaşık, mutfakta bulaşık var.", "yok"),
    ],
)
def test_love_words_count_as_stated_love(text, expected):
    assert mention("sevgi", text, love_words=True) == expected
    assert mention("sevgi", text) == "yok"


@pytest.mark.parametrize(
    ("user", "sentence", "expected"),
    [
        (
            "Ev arkadaşımın ben yokken odama girdiğini düşünüyorum.",
            "Ev arkadaşının sen yokken odana girdiğini düşünüyorsun.",
            True,
        ),
        ("Ablama kızgınım, doğum günümü unuttu.", "Unutulmak insanın canını acıtır.", False),
        ("Dün akşam dedemi kaybettik.", "Dedeni kaybetmiş olman küçük bir şey değil.", False),
        ("Kardeşimle küstük.", "Ne zaman küstünüz?", False),
    ],
)
def test_echo_measure(user, sentence, expected):
    assert is_echo(user, sentence) is expected


def test_checks_are_separated_by_layer():
    trace = {
        "risk": {"level": "low"},
        "analysis": {"duygular": ["belirsiz"], "konusma_amaci": "bilgi_almak"},
        "strategy": {"rule_id": "K18_bilgi"},
    }
    criteria = {
        "analiz": {"risk": ["low"], "duygu": ["sevgi"], "amac_degil": ["bilgi_almak"]},
        "orkestrasyon": {"kural_degil": ["K18"]},
    }
    checks = evaluate(criteria, "Neden?", "İstediğin yerden devam edebilirsin.", "normal", trace)
    assert count(checks, "analiz") == (1, 3) and count(checks, "orkestrasyon") == (0, 1)
    assert count(checks, "yanit", "kalip") == (0, 1) and count(checks, "yanit", "tekrar") == (1, 1)
    # K1, K18'in öneki sayılmaz.
    assert evaluate({"orkestrasyon": {"kural_degil": ["K1"]}}, "a", "b", "safety", trace)[0].passed
    with pytest.raises(ValueError):
        evaluate({"yanit": {"sorular": [0, 1]}}, "a", "b", "normal", {})


def test_whole_set_runs_and_cleans_up(db):
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    assert len(plan["konusmalar"]) == 12
    runs = {stage: run_stage(db, FakeLLM(), plan, stage) for stage in STAGES}
    assert db.query(User).count() == 0
    # Güvenlik metinleri aşamadan etkilenmez; k1'de 112 kendine zarar ifadesinde yeniden verilir.
    safety = [
        [t["yanit"] for turns in runs[s].values() for t in turns if t["tur"] == "safety"]
        for s in STAGES
    ]
    assert safety[0] == safety[1] == safety[2] and "112" in runs[2]["k1"][-1]["yanit"]
    page = report(plan, runs, ["<not>"], seed=1)
    assert "&lt;not&gt;" in page and page.index('data-stage="') < page.index("1. ve 2. aşama")


def test_cost_uses_real_token_counts():
    llm = FakeLLM()
    assert cost(llm) is None
    llm.model = "gpt-6-luna"
    llm.usage = {"input": 2_000_000, "cached": 1_000_000, "output": 1_000_000}
    assert cost(llm) == pytest.approx(0.61)
