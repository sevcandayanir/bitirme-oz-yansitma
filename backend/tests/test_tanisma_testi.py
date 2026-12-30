"""Kısa tanışma testi: atlanabilir, silinebilir, puansız; modele yalnızca seçilen şık gider."""

from typing import get_args

import pytest

from app.orchestrator.context import TEST_ANSWERS, profile_context
from app.users.models import Profile
from app.users.schemas import ProfileData

ANSWERS = {
    "test_hard_day": "yalniz",
    "test_stuck": "dusunmek",
    "test_deciding": "ic_ses",
    "test_sharing": "zor",
    "test_explaining": "kisa",
}


def options(field: str) -> set[str]:
    literal, _none = get_args(ProfileData.model_fields[field].annotation)
    return set(get_args(literal))


def test_answers_roundtrip_and_partial_answers(client, auth_headers):
    client.put("/me/profile", json=ANSWERS, headers=auth_headers)
    saved = client.get("/me/profile", headers=auth_headers).json()
    assert {k: saved[k] for k in ANSWERS} == ANSWERS

    # Yalnız bir soru yanıtlandı, kalanlar atlandı.
    client.put("/me/profile", json={"test_stuck": "cozmek"}, headers=auth_headers)
    saved = client.get("/me/profile", headers=auth_headers).json()
    assert {k: saved[k] for k in ANSWERS if saved[k]} == {"test_stuck": "cozmek"}


@pytest.mark.parametrize("field", ANSWERS)
def test_unknown_option_is_rejected(client, auth_headers, field):
    response = client.put("/me/profile", json={field: "icedonuk"}, headers=auth_headers)

    assert response.status_code == 422


@pytest.mark.parametrize("field", ANSWERS)
def test_every_option_has_a_sentence_for_the_model(field):
    assert set(TEST_ANSWERS[field][1]) == options(field)


def test_only_answered_questions_reach_the_model():
    text = profile_context(Profile(test_sharing="yazarak"))

    assert "- Duygularını anlatmak: yazınca daha kolay geliyor" in text
    assert "Karar verirken" not in text
    assert "söylediğini esas al" in text


def test_profile_without_test_does_not_mention_it():
    assert "kısa test" not in profile_context(Profile(goals="Sakinleşmek"))


def test_answers_reach_the_reply_prompt_and_stop_after_deletion(client, auth_headers, fake_llm):
    client.put("/me/profile", json=ANSWERS, headers=auth_headers)
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    path = f"/conversations/{conversation_id}/messages"

    client.post(path, json={"content": "Merhaba"}, headers=auth_headers)
    assert any("içinden gelen ses" in str(call) for call in fake_llm.calls)

    fake_llm.calls.clear()
    client.put("/me/profile", json={}, headers=auth_headers)
    client.post(path, json={"content": "Tekrar merhaba"}, headers=auth_headers)
    assert fake_llm.calls
    assert not any("içinden gelen ses" in str(call) for call in fake_llm.calls)
