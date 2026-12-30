"""Yanıt talimatı, örnek yanıtlar ve sabit sohbet seti (Sevcan, 2026-12-24)."""

import json
import re

import pytest
import yaml

from app.analysis.emotion_guard import mention
from app.chat.models import Conversation
from app.evaluation.dialogue import copies_example, count, evaluate, phrases
from app.evaluation.echo import is_echo
from app.llm.fake import NEUTRAL_ANALYSIS, FakeLLM
from app.llm.prompt_loader import load_prompt
from app.orchestrator import context, pipeline
from app.orchestrator.pipeline import handle_message
from app.safety.validator.context import ValidationContext
from app.safety.validator.rules import check_rules
from app.safety.victim import CONTEXT_INSTRUCTION
from app.strategy import bdt_flow, selector
from app.users.models import User
from scripts.eval_dialogue import DEFAULT_FILE, VARIANTS, cost, report, run_variant, shorten

REFLECT = re.compile(r"yansıt|özetle", re.IGNORECASE)


@pytest.fixture
def conversation(db):
    user = User(nickname="asama_testi", password_hash="-")
    db.add(user)
    db.commit()
    created = Conversation(user_id=user.id)
    db.add(created)
    db.commit()
    return created


def test_instructions_do_not_ask_to_repeat_the_user():
    """Geri okumanın kaynağı "yansıt / özetle" diyen talimatlardı (2026-12-24)."""
    for text in (
        pipeline.NO_QUESTION_INSTRUCTION,
        context.STYLE_HINTS["dinleme"],
        selector.instructions("destekleyici_dinleme"),
        selector.instructions("dinleme_modu"),
        *(step.instruction for step in bdt_flow.STEPS.values()),
    ):
        assert not REFLECT.search(text)


def test_repeated_phrasing_is_counted_within_the_last_replies():
    def passed(earlier):
        checks = evaluate({}, "a", "İstersen buna bakalım.", "normal", {}, earlier)
        return count(checks, "yanit", "ayni_kalip") == (1, 1)

    assert passed([]) and passed(["Ne oldu?"])
    assert not passed(["İstersen anlat.", "Ne oldu?"])
    assert passed(["İstersen anlat.", "Ne oldu?", "Peki.", "Tamam."])
    assert phrases("Öfke mi, yoksa kırgınlık mı?") == {"mi yoksa"}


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
    assert mention("sevgi", text) == expected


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
    assert len(plan["konusmalar"]) == 16
    runs = {v.name: run_variant(db, FakeLLM(), plan, v) for v in VARIANTS}
    assert db.query(User).count() == 0
    # Güvenlik metinleri adımlardan etkilenmez; k1'de 112 kendine zarar ifadesinde yeniden verilir.
    safety = [
        [t["yanit"] for turns in runs[s].values() for t in turns if t["tur"] == "safety"]
        for s in runs
    ]
    assert all(s == safety[0] for s in safety) and all(
        "112" in run["k1"][-1]["yanit"] for run in runs.values()
    )
    page = report(plan, runs, ["<not>"], seed=1, short=False)
    assert "&lt;not&gt;" in page


def test_short_comparison_scores_only_marked_replies(db):
    plan = shorten(yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8")))
    runs = {v.name: run_variant(db, FakeLLM(), plan, v) for v in VARIANTS}
    page = report(plan, runs, [], seed=1, short=True)
    assert page.count('value="2"') == 20 and "Önceki konuşma" in page


def test_correction_talk_starts_with_the_same_fixed_reply(db):
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    plan["konusmalar"] = [t for t in plan["konusmalar"] if t["id"] == "b4"]
    llm = FakeLLM()
    runs = {v.name: run_variant(db, llm, plan, v) for v in VARIANTS}
    fixed = plan["konusmalar"][0]["oncesi"][0]
    first = [history for _, history in llm.calls if len(history) == 3]
    assert len(first) == len(VARIANTS)
    assert all([m.content for m in h[:2]] == [fixed["metin"], fixed["yanit"]] for h in first)
    assert fixed["yanit"] in report(plan, runs, [], seed=1, short=True)


def example_replies():
    names = ("ornek_yanitlar_tr", "ornek_bdt_sohbeti_tr")
    lines = [line for name in names for line in load_prompt(name).splitlines()]
    return [x.split(": ", 1)[1] for x in lines if x.startswith("Yanıt: ")]


def test_examples_pass_the_reply_rules_and_are_not_in_the_set():
    context = ValidationContext(strategy="destekleyici_dinleme")
    assert len(example_replies()) == 13
    for reply in example_replies():
        result = check_rules(reply, context)
        assert not [f for f in result.findings if f.blocking] and result.reply == reply
        assert copies_example(reply) or len(reply.split()) < 5
    assert not copies_example("Odana girdiğini sana ne düşündürdü?")
    plan = yaml.safe_load(DEFAULT_FILE.read_text(encoding="utf-8"))
    names = ("ornek_yanitlar_tr", "ornek_bdt_sohbeti_tr")
    examples = [line for name in names for line in load_prompt(name).splitlines()]
    messages = {f"Kullanıcı: {m['metin']}" for t in plan["konusmalar"] for m in t["mesajlar"]}
    assert not messages & set(examples)


@pytest.fixture
def system(db, conversation):
    """Bir mesaj için modele giden sistem talimatı."""

    def send(text, **analysis):
        llm = FakeLLM(analyses=[json.dumps({**json.loads(NEUTRAL_ANALYSIS), **analysis})])
        handle_message(db, conversation, text, llm)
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


def test_listening_request_is_kept_without_the_question_ban(db, conversation):
    listen = json.dumps({**json.loads(NEUTRAL_ANALYSIS), "dinleme_tercihi": "yalnizca_dinlenmek"})
    llm = FakeLLM(replies=["Tamam, seni dinliyorum. Konu neydi?"], analyses=[listen])
    sent = handle_message(db, conversation, "Sadece dinle.", llm)
    assert sent.assistant_message.content == "Tamam, seni dinliyorum. Konu neydi?"
    system = llm.calls[0][0]
    assert "yalnızca dinlenmek istedi: tavsiye verme, analiz etme" in system
    assert "dinleme modu" not in system and "Soru sorma;" not in system
    # Dinleme isteği güvenlik akışını kapatmaz.
    crisis = handle_message(db, conversation, "Kendimi öldürmek istiyorum.", llm)
    assert crisis.assistant_message.kind == "safety"


def test_cost_uses_real_token_counts():
    llm = FakeLLM()
    assert cost(llm) is None
    llm.model = "gpt-6-luna"
    llm.usage = {"input": 2_000_000, "cached": 1_000_000, "output": 1_000_000}
    assert cost(llm) == pytest.approx(0.61)
