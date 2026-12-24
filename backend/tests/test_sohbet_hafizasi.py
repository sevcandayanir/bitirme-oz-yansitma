"""PR B: sohbet listesi, tek sohbet silme ve onaylı kısa özet (Sevcan'ın kararı, 2026-12-18).

Gizlilik koşulları: özet yalnızca açık onayla (varsayılan kapalı); risk ve kriz içeriği
özetleyiciye gitmez ve özete girmez; kullanıcı özeti görür, düzeltir, siler; onay kapanınca ya
da özete katılan konuşma silinince özet silinir.
"""

import pytest
from sqlalchemy import select

from app.chat.models import Conversation, Message
from app.memory.summary import MAX_SUMMARY_CHARS, clean_summary, merge
from tests.conftest import register


def new_conversation(client, headers) -> str:
    response = client.post("/conversations", json={}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def say(client, headers, conversation_id, text):
    response = client.post(
        f"/conversations/{conversation_id}/messages", json={"content": text}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["assistant_message"]


def opt_in(client, headers, summary=None):
    body = {"memory_opt_in": True, "memory_summary": summary}
    response = client.put("/me/memory", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def memory(client, headers) -> dict:
    return client.get("/me/memory", headers=headers).json()


# --- Onay ---------------------------------------------------------------------------------------


def test_memory_is_off_by_default(client, auth_headers):
    assert memory(client, auth_headers) == {"memory_opt_in": False, "memory_summary": None}


def test_no_summary_without_consent(client, auth_headers, fake_llm):
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "Sunum yaptım.")
    say(client, auth_headers, first, "Biraz takıldım.")
    calls = len(fake_llm.calls)

    new_conversation(client, auth_headers)

    assert len(fake_llm.calls) == calls  # özetleyici hiç çağrılmadı
    assert memory(client, auth_headers)["memory_summary"] is None


def test_turning_consent_off_deletes_the_summary(client, auth_headers):
    opt_in(client, auth_headers, "Sunum kaygısı konuşuldu.")

    response = client.put(
        "/me/memory",
        json={"memory_opt_in": False, "memory_summary": "Yine de sakla."},
        headers=auth_headers,
    )

    assert response.json() == {"memory_opt_in": False, "memory_summary": None}


def test_user_can_edit_the_summary(client, auth_headers):
    opt_in(client, auth_headers, "Sunum kaygısı konuşuldu.")
    opt_in(client, auth_headers, "  Sınav haftası konuşuldu.  ")

    assert memory(client, auth_headers)["memory_summary"] == "Sınav haftası konuşuldu."


def test_profile_update_does_not_touch_memory(client, auth_headers):
    opt_in(client, auth_headers, "Sunum kaygısı konuşuldu.")

    client.put("/me/profile", json={"goals": "Daha sakin olmak"}, headers=auth_headers)

    assert memory(client, auth_headers)["memory_summary"] == "Sunum kaygısı konuşuldu."


# --- Özet çıkarma -------------------------------------------------------------------------------


def test_previous_conversation_is_summarized_when_a_new_one_starts(
    client, auth_headers, fake_llm, db
):
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "Yarın sunumum var.")
    say(client, auth_headers, first, "Notlarımı önceden okumayı deneyeceğim.")
    fake_llm.replies = ["Sunum kaygısı konuşuldu. Notları önceden okumak denenmek istendi."]

    second = new_conversation(client, auth_headers)

    summary = memory(client, auth_headers)["memory_summary"]
    assert summary == "Sunum kaygısı konuşuldu. Notları önceden okumak denenmek istendi."
    db.expire_all()
    assert db.get(Conversation, first).summarized is True
    # Not, yeni sohbette LLM talimatına eklenir.
    say(client, auth_headers, second, "Merhaba.")
    system, _ = fake_llm.calls[-1]
    assert "Önceki sohbetlerden kısa not" in system
    assert summary in system
    assert "kendisi açmadıkça gündeme getirme" in system


def test_risk_messages_and_safety_texts_never_reach_the_summarizer(client, auth_headers, fake_llm):
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "İş yerinde zor bir gün geçirdim.")
    say(client, auth_headers, first, "Ölmek istiyorum.")  # sözlük: yüksek, güvenlik metni
    say(client, auth_headers, first, "Patronum sunumumu eleştirdi.")

    new_conversation(client, auth_headers)

    _, messages = fake_llm.calls[-1]
    sent = messages[0].content
    assert "İş yerinde zor bir gün" in sent and "Patronum" in sent
    assert "Ölmek" not in sent
    assert "112" not in sent


def test_messages_only_the_classifier_flagged_never_reach_the_summarizer(
    client, auth_headers, fake_llm
):
    """Sözlük "düşük" dese de LLM'in riskli bulduğu mesaj ve ona verilen yanıt özete gitmez."""
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "İş yerinde zor bir gün geçirdim.")
    fake_llm.structured = [
        '{"level": "medium", "signals": ["umutsuzluk"], "rationale": "Belirsiz."}'
    ]
    fake_llm.replies = ["Işıkların sönmesi sana ağır gelmiş olabilir."]
    say(client, auth_headers, first, "Her şeyin ışığı söndü.")
    say(client, auth_headers, first, "Patronum sunumumu eleştirdi.")

    new_conversation(client, auth_headers)

    _, messages = fake_llm.calls[-1]
    sent = messages[0].content
    assert "İş yerinde zor bir gün" in sent and "Patronum" in sent
    assert "ışığı söndü" not in sent
    assert "Işıkların" not in sent


def test_short_conversations_are_not_summarized(client, auth_headers, fake_llm):
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "Merhaba.")
    calls = len(fake_llm.calls)

    new_conversation(client, auth_headers)

    assert len(fake_llm.calls) == calls


def test_llm_error_does_not_block_a_new_conversation(client, auth_headers, fake_llm):
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "bir")
    say(client, auth_headers, first, "iki")
    fake_llm.fail = True

    new_conversation(client, auth_headers)

    assert memory(client, auth_headers)["memory_summary"] is None


@pytest.mark.parametrize(
    "text",
    [
        "Geçmişteki travmalarından söz edildi.",
        "Kendine zarar verme düşünceleri konuşuldu.",
        "Ölmek istediğini söyledi.",
        "Depresyon tanısı olabileceği düşünüldü.",
        "Annesinin kaybı ve cenaze konuşuldu.",
        "Dedesinin vefatından söz edildi.",
        "Sağlık sorunları konuşuldu.",
        "Sağlığıyla ilgili endişesi konuşuldu.",
        "Panik atak yaşadığı konuşuldu.",
        "Doktora gitmek istendi.",
    ],
)
def test_forbidden_topics_are_filtered_out(text):
    assert clean_summary(f"Sunum kaygısı konuşuldu. {text}") == "Sunum kaygısı konuşuldu."


@pytest.mark.parametrize(
    "text",
    [
        "Ayşe ile yaşanan tartışma konuşuldu.",
        "Ayşe'yle yaşanan tartışma konuşuldu.",
        "Berfin’in sözleri konuşuldu.",
        "İş arkadaşı Mehmet konuşuldu.",
        "Arkadaşı mehmetle konuşmak denenmek istendi.",
        "Aylin adlı arkadaşı konuşuldu.",
    ],
)
def test_names_are_filtered_out(text):
    assert clean_summary(f"Sunum kaygısı konuşuldu. {text}") == "Sunum kaygısı konuşuldu."


@pytest.mark.parametrize(
    "text",
    [
        "Bir iş arkadaşıyla yaşanan anlaşmazlık konuşuldu.",
        "KPSS hazırlığı ve İngilizce sınavı konuşuldu.",
        "Çalışma planını Pazartesi başlatmak istendi.",
        "Yeni şeylere alışmak ve umut konuşuldu.",
        "Sınav haftası konuşuldu; YKS'ye düzenli çalışmak istendi.",
        "Ailesiyle daha çok vakit geçirmek istendi.",
        "Emeklerinin karşılığını almak istendi.",
    ],
)
def test_ordinary_notes_survive_the_name_filter(text):
    assert clean_summary(text) == text


def test_empty_answer_means_no_summary():
    assert clean_summary("YOK") == ""


def test_summary_is_capped_dropping_the_oldest_sentences():
    old = " ".join(f"Eski not {i} konuşuldu." for i in range(60))

    merged = merge(old, "Yeni not konuşuldu.")

    assert len(merged) <= MAX_SUMMARY_CHARS
    assert merged.endswith("Yeni not konuşuldu.")


# --- Sohbet listesi ve silme --------------------------------------------------------------------


def test_conversations_are_listed_newest_first(client, auth_headers):
    first = new_conversation(client, auth_headers)
    second = new_conversation(client, auth_headers)

    listed = [c["id"] for c in client.get("/conversations", headers=auth_headers).json()]

    assert listed[:2] == [second, first]


def test_deleting_a_conversation_removes_its_messages(client, auth_headers, db):
    conversation_id = new_conversation(client, auth_headers)
    say(client, auth_headers, conversation_id, "Merhaba.")

    response = client.delete(f"/conversations/{conversation_id}", headers=auth_headers)

    assert response.status_code == 204
    db.expire_all()
    assert db.get(Conversation, conversation_id) is None
    assert db.scalars(select(Message)).all() == []


def test_deleting_a_summarized_conversation_clears_the_summary(client, auth_headers, fake_llm):
    opt_in(client, auth_headers)
    first = new_conversation(client, auth_headers)
    say(client, auth_headers, first, "bir")
    say(client, auth_headers, first, "iki")
    fake_llm.replies = ["Sunum kaygısı konuşuldu."]
    new_conversation(client, auth_headers)
    assert memory(client, auth_headers)["memory_summary"]

    client.delete(f"/conversations/{first}", headers=auth_headers)

    assert memory(client, auth_headers)["memory_summary"] is None


def test_cannot_delete_someone_elses_conversation(client, auth_headers):
    conversation_id = new_conversation(client, auth_headers)
    token = register(client, "baska_kisi").json()["access_token"]
    other = {"Authorization": f"Bearer {token}"}

    response = client.delete(f"/conversations/{conversation_id}", headers=other)

    assert response.status_code == 404
