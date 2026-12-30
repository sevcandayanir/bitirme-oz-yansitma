"""Tanışma/profil bilgisinin LLM talimatına eklenmesi."""

from app.orchestrator.context import profile_context
from app.users.models import Profile
from app.users.schemas import ProfileData


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


def test_empty_profile_adds_nothing():
    assert profile_context(None) is None
    assert profile_context(Profile()) is None


def test_only_filled_fields_are_included():
    text = profile_context(
        Profile(age_range="18-24", stated_concerns="Sınav kaygısı", preferred_style="soru")
    )

    assert "- Yaş aralığı: 18-24" in text
    assert "- Buraya gelme nedeni: Sınav kaygısı" in text
    assert "Düşünmeye davet eden" in text
    assert "Medeni durum" not in text
    assert "tanı koyma" in text


def test_no_trusted_person_points_to_professional_support():
    text = profile_context(Profile(has_trusted_person="hayir"))

    assert "uzman" in text


def test_onboarding_fields_roundtrip(client, auth_headers):
    body = {
        "age_range": "25-34",
        "marital_status": "Bekâr",
        "education_occupation": "Öğrenci",
        "stated_concerns": "İlişkimde sık tartışıyoruz",
        "goals": "Kendimi daha iyi anlamak",
        "preferred_style": "karisik",
        "has_trusted_person": "evet",
    }

    assert client.put("/me/profile", json=body, headers=auth_headers).status_code == 200
    saved = client.get("/me/profile", headers=auth_headers).json()

    assert {k: saved[k] for k in body} == body


def test_invalid_style_is_rejected(client, auth_headers):
    response = client.put("/me/profile", json={"preferred_style": "terapi"}, headers=auth_headers)

    assert response.status_code == 422


def test_profile_reaches_llm_system_prompt(client, auth_headers, fake_llm):
    client.put(
        "/me/profile",
        json={"education_occupation": "Bilgisayar mühendisliği öğrencisi", "goals": "Sakinleşmek"},
        headers=auth_headers,
    )
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]

    send(client, auth_headers, conversation_id, "Merhaba")

    system, _ = fake_llm.calls[0]
    assert "Bilgisayar mühendisliği öğrencisi" in system
    assert "Sakinleşmek" in system


def test_cleared_profile_is_no_longer_sent(client, auth_headers, fake_llm):
    client.put("/me/profile", json={"goals": "Sakinleşmek"}, headers=auth_headers)
    client.put("/me/profile", json={}, headers=auth_headers)  # kullanıcı bilgilerini sildi
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]

    send(client, auth_headers, conversation_id, "Merhaba")

    system, _ = fake_llm.calls[0]
    assert "Sakinleşmek" not in system
    assert "paylaştıkları" not in system


def test_profile_text_is_not_stored_in_trace(client, auth_headers, db):
    from sqlalchemy import select

    from app.orchestrator.models import PipelineTrace

    client.put("/me/profile", json={"goals": "Gizli hedef"}, headers=auth_headers)
    conversation_id = client.post("/conversations", json={}, headers=auth_headers).json()["id"]
    send(client, auth_headers, conversation_id, "Merhaba")

    trace = db.scalar(select(PipelineTrace)).data
    assert trace["llm"]["profile_context"] is True
    assert "Gizli hedef" not in str(trace)


def test_removed_choice_in_an_old_profile_reads_as_empty():
    assert ProfileData.model_validate(Profile(preferred_style="dinleme")).preferred_style is None
