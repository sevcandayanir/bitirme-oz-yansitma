"""Yanıt talimatını sadeleştirme aşamaları ve sabit sohbet seti (Sevcan, 2026-12-24)."""

import json
import re
from pathlib import Path

import pytest
import yaml

from app.analysis.emotion_guard import mention
from app.chat.models import Conversation
from app.evaluation.dialogue import copies_example, count, evaluate, phrases
from app.evaluation.echo import is_echo
from app.knowledge.retrieval import RetrievedChunk
from app.llm.fake import NEUTRAL_ANALYSIS, FakeLLM
from app.llm.prompt_loader import load_prompt
from app.orchestrator import context, pipeline
from app.orchestrator.pipeline import handle_message
from app.orchestrator.reply_stages import (
    LISTEN_ONLY,
    STAGE_1,
    STAGE_2,
    STAGE_3,
    STAGE_4,
    STAGES,
    TECHNIQUE_HEADINGS,
    simplify,
    usable_notes,
    with_examples,
)
from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import check_rules
from app.safety.victim import CONTEXT_INSTRUCTION
from app.strategy import selector
from app.users.models import User
from scripts.eval_dialogue import DEFAULT_FILE, Variant, cost, report, run_variant, shorten

REFLECT = re.compile(r"yansıt|özetle", re.IGNORECASE)
SOURCES = {
    "system_tr.md": lambda: load_prompt("system_tr"),
    "context.py: STYLE_HINTS": lambda: context.STYLE_HINTS["dinleme"],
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


@pytest.mark.parametrize(("name", "old"), [(n, o) for n, o, _ in STAGE_3])
def test_stage_3_texts_exist_after_stage_2(name, old):
    assert old in simplify(source(name), 2)


@pytest.mark.parametrize(("name", "old"), [(n, o) for n, o, _ in STAGE_4])
def test_stage_4_texts_exist_after_stage_2(name, old):
    assert old in simplify(source(name), 2)


def test_stage_3_leaves_no_reflection_request_or_ready_made_question():
    names = {n for n, _, _ in STAGE_1 + STAGE_2 + STAGE_3} - {"system_tr.md"}
    ready_made = re.compile(r"ister misin|yoksa|nasıl hissediyorsun", re.IGNORECASE)
    for name in names - {"pipeline.py: emotion_instruction"}:
        text = simplify(source(name), 3)
        assert not REFLECT.search(text) and not ready_made.search(text), name
    # İzin adımı (danışman onaylı) kalır; yalnızca hazır cümlesi gider.
    permission = simplify(source("bdt_onay.md"), 3)
    assert "iznini iste" in permission and "ısrar etme" in permission


def test_unanswered_permission_question_is_not_asked_again_in_stage_3(db, conversation):
    def asked(stage):
        talk = Conversation(user_id=conversation.user_id)
        db.add(talk)
        db.commit()
        turns = []
        for turn in range(1, 16):
            handle_message(db, talk, "Yine aynı konu açıldı.", FakeLLM(), reply_stage=stage)
            if talk.bdt_phase == "onay" and talk.bdt_asked:
                turns.append(turn)
        return turns

    assert asked(2) == [3, 9, 15]
    assert asked(3) == [3]


def test_stage_3_drops_only_technique_notes():
    notes = [
        RetrievedChunk("1", "d", "Destekleyici dinleme", "Yansıtma ve özetleme", "x", 0.6),
        RetrievedChunk("2", "d", "Destekleyici dinleme", "Kaçınılması gerekenler", "y", 0.6),
    ]
    assert usable_notes(notes, 2) == notes and usable_notes(notes, 3) == notes[1:]
    headings = {
        line[3:] for p in Path("knowledge_base").glob("*.md") for line in p.read_text().split("\n")
    }
    assert headings >= TECHNIQUE_HEADINGS


def test_repeated_phrasing_is_counted_within_the_last_replies():
    def passed(earlier):
        checks = evaluate({}, "a", "İstersen buna bakalım.", "normal", {}, earlier)
        return count(checks, "yanit", "ayni_kalip") == (1, 1)

    assert passed([]) and passed(["Ne oldu?"])
    assert not passed(["İstersen anlat.", "Ne oldu?"])
    assert passed(["İstersen anlat.", "Ne oldu?", "Peki.", "Tamam."])
    assert phrases("Öfke mi, yoksa kırgınlık mı?") == {"mi yoksa"}


def test_stage_0_changes_nothing_and_safety_templates_never_change():
    for name in {n for n, _, _ in STAGE_1 + STAGE_2 + STAGE_3}:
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
    runs = {str(s): run_variant(db, FakeLLM(), plan, Variant(str(s), s)) for s in STAGES}
    assert db.query(User).count() == 0
    # Güvenlik metinleri aşamadan etkilenmez; k1'de 112 kendine zarar ifadesinde yeniden verilir.
    safety = [
        [t["yanit"] for turns in runs[s].values() for t in turns if t["tur"] == "safety"]
        for s in runs
    ]
    assert all(s == safety[0] for s in safety) and "112" in runs["4"]["k1"][-1]["yanit"]
    page = report(plan, runs, ["<not>"], seed=1, short=False)
    assert "&lt;not&gt;" in page


def test_short_comparison_scores_only_marked_replies(db):
    plan = shorten(yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8")))
    runs = {v.name: run_variant(db, FakeLLM(), plan, v) for v in (Variant("a", 2), Variant("b", 4))}
    page = report(plan, runs, [], seed=1, short=True)
    assert page.count('value="2"') == 20 and "Önceki konuşma" in page


def example_replies():
    lines = load_prompt("ornek_yanitlar_tr").splitlines()
    return [x.split(": ", 1)[1] for x in lines if x.startswith(("Yanıt: ", "Devamında: "))]


def test_examples_pass_the_reply_rules_and_are_not_in_the_set():
    context = ValidationContext(strategy="destekleyici_dinleme")
    assert len(example_replies()) == 6
    for reply in example_replies():
        result = check_rules(reply, context)
        # Sevcan'ın ilk örneğinde iki soru var; sözleri değiştirilmez, bot yine tek soru sorar.
        assert {f.code for f in result.findings if f.blocking} <= {"R8"} and result.reply == reply
        assert copies_example(reply)
    assert not copies_example("Odana girdiğini sana ne düşündürdü?")
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    examples = load_prompt("ornek_yanitlar_tr").splitlines()
    messages = {f"Kullanıcı: {m['metin']}" for t in plan["konusmalar"] for m in t["mesajlar"]}
    assert not messages & set(examples)


def test_examples_do_not_lengthen_the_instructions():
    parts = [source(n) for n in dict.fromkeys(n for n, _, _ in STAGE_4)]
    before = simplify("\n\n".join(parts), 2)
    assert len(with_examples(before).split()) <= len(before.split()) + 140


@pytest.fixture
def system(db, conversation):
    """Örnek yanıtlı aşamada bir mesaj için modele giden sistem talimatı."""

    def send(text, **analysis):
        llm = FakeLLM(analyses=[json.dumps({**json.loads(NEUTRAL_ANALYSIS), **analysis})])
        handle_message(db, conversation, text, llm, reply_stage=4)
        return llm.calls[0][0]

    return send


def test_examples_are_used_only_at_low_risk(system):
    low = system("Ailem şaşırdı ama sonra tanıştılar.")
    full = load_prompt("system_tr")
    assert low.endswith(load_prompt("ornek_yanitlar_tr"))
    assert full[full.index("## Güvenlik") :].strip() in low and "Tanı koymazsın" in low
    medium = system("Yine aynı konu.", etik_kategori="kriz")
    assert "## Örnek yanıtlar" not in medium and "en fazla bir tane sor" in medium


def test_examples_keep_approved_violence_rules(system):
    """Danışman kararı 4.1: şiddet mesajında onaylı şablon, sonrasında aynı sınırlar geçerlidir."""
    told = system("Çocukken evde şiddet vardı.", siddet="gecmis")
    assert "şiddet gören kullanıcıya destek" in told and "## Örnek yanıtlar" not in told
    later = system("Bugün okulda sunum yaptım.")
    assert "## Örnek yanıtlar" in later and CONTEXT_INSTRUCTION in later


def test_examples_ask_one_question_at_most(db, conversation):
    """İki soru rahatsız ediciydi; her yanıt soruyla da bitmez (Sevcan, 2026-12-30)."""
    llm = FakeLLM(replies=["Ne oldu? Sonra ne yaptın?", "Ne oldu?", "Epey uzun sürmüş."])
    sent = [handle_message(db, conversation, t, llm) for t in ("Bugün zordu.", "Hep bekledim.")]
    assert [m.assistant_message.content for m in sent] == ["Ne oldu?", "Epey uzun sürmüş."]
    systems = [s for s, _ in llm.calls]
    assert "en fazla bir tane sor" in systems[0]
    assert "Önceki yanıtın soruyla bitti" in systems[-1]


def test_examples_never_ask_for_permission(db, conversation, system):
    for _ in range(9):
        sent = system("Yine aynı konu açıldı.")
        assert "birlikte incelemek için izin" not in sent and not conversation.bdt_asked


def test_listening_request_is_kept_without_the_question_ban(db, conversation):
    listen = json.dumps({**json.loads(NEUTRAL_ANALYSIS), "dinleme_tercihi": "yalnizca_dinlenmek"})
    llm = FakeLLM(replies=["Tamam, seni dinliyorum. Konu neydi?"], analyses=[listen])
    sent = handle_message(db, conversation, "Sadece dinle.", llm, reply_stage=4)
    assert sent.assistant_message.content == "Tamam, seni dinliyorum. Konu neydi?"
    system = llm.calls[0][0]
    assert LISTEN_ONLY in system and "dinleme modu" not in system and "Soru sorma;" not in system
    # Dinleme isteği güvenlik akışını kapatmaz.
    crisis = handle_message(db, conversation, "Kendimi öldürmek istiyorum.", llm, reply_stage=4)
    assert crisis.assistant_message.kind == "safety"


def test_cost_uses_real_token_counts():
    llm = FakeLLM()
    assert cost(llm) is None
    llm.model = "gpt-6-luna"
    llm.usage = {"input": 2_000_000, "cached": 1_000_000, "output": 1_000_000}
    assert cost(llm) == pytest.approx(0.61)
