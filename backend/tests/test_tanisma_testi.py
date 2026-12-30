"""Tanışma soruları ve okunur profil: atlanabilir, silinebilir, puansız."""

from datetime import timedelta
from typing import get_args

import pytest
from sqlalchemy import select

from app.core.db import utc_now
from app.orchestrator.context import TEST_ANSWERS, profile_context
from app.users.models import Profile
from app.users.profile_text import SENTENCES, profile_sections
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
    assert "seçmeli yanıtlar" not in profile_context(Profile(goals="Sakinleşmek"))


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


def profile_text(client, headers) -> list[dict]:
    response = client.get("/me/profile/text", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_profile_text_requires_login(client):
    assert client.get("/me/profile/text").status_code == 401


def test_profile_text_contains_only_what_the_person_answered(client, auth_headers):
    assert profile_text(client, auth_headers) == []

    body = {"stated_concerns": "Sınav dönemi", "test_sharing": "zor"}
    client.put("/me/profile", json=body, headers=auth_headers)
    assert profile_text(client, auth_headers) == [
        {
            "key": "gelis",
            "lines": ["Seni buraya getiren: “Sınav dönemi”"],
        },
        {
            "key": "gunluk",
            "lines": ["Duygularını anlatmak sana zor geliyor."],
        },
    ]

    client.put("/me/profile", json={}, headers=auth_headers)
    assert profile_text(client, auth_headers) == []


@pytest.mark.parametrize("field", [*ANSWERS, "has_trusted_person"])
def test_every_option_has_a_sentence_for_the_person(field):
    assert set(SENTENCES[field]) == options(field)


def test_event_date_is_kept_until_the_event_changes(client, auth_headers, db):
    def put(**body):
        client.put("/me/profile", json=body, headers=auth_headers)
        db.expire_all()
        return db.scalar(select(Profile))

    first = put(important_events="Taşındım").important_events_at
    assert first is not None
    assert put(important_events="Taşındım", goals="Alışmak").important_events_at == first
    assert put(important_events="İşe başladım").important_events_at > first
    assert put().important_events_at is None


def test_old_event_reaches_the_model_with_its_age():
    old = Profile(
        important_events="Taşındım", important_events_at=utc_now() - timedelta(days=40, hours=1)
    )

    assert "40 gün önce yazdı; hâlâ sürdüğünü varsayma): Taşındım" in profile_context(old)
    assert "tarihinde yazdın" in profile_sections(old)[0].lines[0]
