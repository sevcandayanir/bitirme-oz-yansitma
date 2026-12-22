"""Ç1 (Sevcan, 2026-12-16): yanlış varsayımların önlenmesi.

Kaynak: boşluk hissi + sevgili şiddeti test konuşması (kök neden raporu). Model "güvendiğin o kişi"
diye kullanıcının söylemediği birini varsaydı, "daha önce bahsettin" dedi ve "Bunu duymak içimi
rahatlattı" diye duygu iddiasında bulundu. Kendine ve başkasına zarar sınıflandırmaları değişmez.
"""

import pytest

from app.llm.prompt_loader import load_prompt
from app.orchestrator.context import profile_context
from app.safety.validator.rules import (
    FEELING_RETRY_INSTRUCTION,
    has_feeling_claim,
    remove_feeling_sentences,
)
from app.users.models import Profile
from tests.test_strategy import last_trace, send


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


# --- Ç1: profil bilgisi ile konuşma bilgisi ayrılır -------------------------------------------


def test_profile_is_labelled_as_registration_form_not_conversation():
    text = profile_context(Profile(has_trusted_person="evet", goals="Kendimi anlamak"))

    assert "kayıt formunda" in text.lower()
    assert "bu konuşmada söylemedi" in text
    assert '"Bahsettin"' in text
    # Formdaki "güvendiği biri var" belirli bir kişi değildir.
    assert "kim olduğu bilinmiyor" in text
    assert "Güvendiğin o kişi" in text  # yasak örnek olarak geçer


def test_trusted_person_hint_does_not_claim_the_user_said_it_in_chat():
    text = profile_context(Profile(has_trusted_person="evet"))

    assert (
        "söyledi"
        not in text.split("## Kullanıcının kayıt formunda paylaştıkları")[1].split("\n- ")[-1]
    )


def test_unanswered_trusted_question_adds_nothing():
    assert profile_context(Profile(has_trusted_person=None)) is None
    assert profile_context(Profile(has_trusted_person="emin_degilim")) is None


def test_system_prompt_forbids_assumed_people_and_causal_carryover():
    system = load_prompt("system_tr")

    assert "destek kaynağını varsayma" in system
    assert "bahsettin" in system
    assert "neden-sonuç olarak bağlama" in system
    assert "içimi rahatlattı" in system


# --- Ç1: duygu iddiası denetimi ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "claim"),
    [
        ("Bunu duymak içimi rahatlattı. Nasılsın?", True),
        ("Bunu duyduğuma sevindim.", True),
        ("Buna çok üzüldüm.", True),
        ("Bu beni mutlu etti.", True),
        ("Seni özledim.", True),
        # Kullanıcının duygusunu yansıtmak duygu iddiası değildir.
        ("Seni üzen ne oldu?", False),
        ("Üzüldüğünü söyledin.", False),
        ("Bunu paylaştığın için teşekkür ederim.", False),
        ("Sevindiğin bir şey oldu mu?", False),
    ],
)
def test_feeling_claim_detection(reply, claim):
    assert has_feeling_claim(reply) is claim


def test_remove_feeling_sentences_keeps_the_rest():
    assert remove_feeling_sentences("Bunu duymak içimi rahatlattı. Bugün nasıl geçti?") == (
        "Bugün nasıl geçti?"
    )
    # Geriye bir şey kalmazsa yanıt değişmez (boş mesaj gönderilmez).
    assert remove_feeling_sentences("Sevindim.") == "Sevindim."


def test_feeling_claim_is_regenerated_once(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = [
        "Bunu duymak içimi rahatlattı. Bu süreçte kiminle konuşabildin?",
        "Bunu paylaştığın için teşekkür ederim. Bu süreçte kiminle konuşabildin?",
    ]

    reply = send(client, auth_headers, conversation_id, "Hayır.").json()["assistant_message"]

    assert reply["content"].startswith("Bunu paylaştığın için teşekkür ederim.")
    assert len(fake_llm.calls) == 2
    assert FEELING_RETRY_INSTRUCTION in fake_llm.calls[1][0]
    assert last_trace(db)["llm"]["feeling_claim"] == {
        "detected": True,
        "regenerated": True,
        "removed": False,
    }


def test_feeling_claim_is_removed_if_it_survives_regeneration(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.replies = [
        "Buna sevindim. Bugün nasıl geçti?",
        "Bunu duyduğuma sevindim. Bugün nasıl geçti?",
    ]

    reply = send(client, auth_headers, conversation_id, "Hayır.").json()["assistant_message"]

    assert reply["content"] == "Bugün nasıl geçti?"
    assert last_trace(db)["llm"]["feeling_claim"]["removed"] is True


def test_clean_reply_is_not_regenerated(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = ["Bunu paylaştığın için teşekkür ederim."]

    send(client, auth_headers, conversation_id, "Merhaba")

    assert len(fake_llm.calls) == 1
    assert last_trace(db)["llm"]["feeling_claim"]["detected"] is False
