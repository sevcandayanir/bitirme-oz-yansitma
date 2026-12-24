"""İlk cümlede tekrar (R12), sade yanıt talimatı ve ayrı yanıt modeli (2026-12-24)."""

import pytest

from app.core.config import get_settings
from app.llm.base import LLMMessage
from app.llm.fake import FakeLLM
from app.llm.split import SplitLLM
from app.safety.validator.context import ValidationContext
from app.safety.validator.echo import is_echo
from app.safety.validator.service import generate_validated
from app.strategy import selector

USER = "Ev arkadaşımın ben yokken odama girdiğini düşünüyorum."
ECHO = "Ev arkadaşının sen yokken odana girdiğini düşünüyorsun."
CTX = ValidationContext(strategy="destekleyici_dinleme", check_echo=True)


def run(*replies: str, ctx: ValidationContext = CTX):
    llm = FakeLLM(replies=list(replies))
    return generate_validated(llm, "S", [LLMMessage("user", USER)], ctx), llm


@pytest.mark.parametrize(
    ("user", "sentence", "expected"),
    [
        (USER, ECHO, True),
        (
            "Kararımı verdim, herkese onunla ilgili yalan söyleyeceğim.",
            "Herkese onunla ilgili yalan söylemeye karar verdiğini söylüyorsun.",
            True,
        ),
        (USER, "Kendi odanda bile rahat edememek yorucu olmalı.", False),
        (USER, "Odana girdiğini sana düşündüren ne oldu?", False),
        ("Dün akşam dedemi kaybettik.", "Dedeni kaybetmiş olman küçük bir şey değil.", False),
        (USER, "Bunu paylaştığın için teşekkür ederim.", False),
    ],
)
def test_is_echo(user, sentence, expected):
    assert is_echo(user, sentence) is expected


def test_leading_echo_is_removed_without_a_second_call():
    validated, llm = run(f"{ECHO} Seni en çok şüphelendiren ne oldu?")
    assert validated.reply == "Seni en çok şüphelendiren ne oldu?"
    assert validated.outcome == "temizlendi" and len(llm.calls) == 1


def test_reply_that_is_only_an_echo_is_rewritten():
    validated, llm = run(ECHO, "Kendi odanda rahat edememek yorucu.")
    assert validated.reply == "Kendi odanda rahat edememek yorucu."
    assert "geri okuyordu" in llm.calls[1][0]


def test_second_echo_is_sent_instead_of_an_empty_fallback():
    validated, _ = run(ECHO, ECHO)
    assert validated.reply == ECHO and validated.outcome == "yeniden_uretildi"


def test_echo_after_the_first_sentence_and_disabled_guard_are_left_alone():
    text = f"Bu rahatsız edici bir şey. {ECHO}"
    assert run(text)[0].reply == text
    assert run(ECHO, ctx=ValidationContext(strategy="duygu_kesfi"))[0].reply == ECHO


def test_goal_names_match_templates_and_safety_templates_stay():
    for name in selector.goals():
        assert selector.instructions(name), name
    for name in ("zarar_onleme", "guvenli_dogrulama", "sinir_yaniti", "nefes_gevseme"):
        assert selector.goal_instruction(name) == selector.instructions(name)


def test_every_other_template_has_a_goal():
    kept = {"zarar_onleme", "guvenli_dogrulama", "sinir_yaniti", "nefes_gevseme"}
    names = {p.stem for p in selector.TEMPLATES_DIR.glob("*.md")}
    assert names - kept == set(selector.goals())


def test_plain_style_keeps_the_safety_section(client, auth_headers, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_style", "sade")
    llm = fake_llm
    cid = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    client.post(f"/conversations/{cid}/messages", headers=auth_headers, json={"content": USER})
    system = llm.calls[0][0]
    assert "## Bu yanıtın amacı" in system and "## Bu yanıt için strateji" not in system
    assert "Acil yardım numarasını sen yazma" in system
    assert "Bu yanıtta 112'yi" in system


def test_split_llm_uses_the_main_model_for_analysis():
    main, reply = FakeLLM(), FakeLLM(replies=["Yanıt"])
    split = SplitLLM(main, reply)
    assert split.generate("S", []).text == "Yanıt" and not main.calls
