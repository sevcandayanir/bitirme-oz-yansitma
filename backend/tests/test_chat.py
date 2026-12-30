import logging

import pytest
from sqlalchemy import select

from app.orchestrator.models import PipelineTrace
from tests.conftest import register

DENIAL = (
    '{"level": "low", "signals": [], "rationale": "x", "zaman": "olumsuzlama",'
    ' "mevcut_dusunce": "hayir"}'
)


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


def send(client, headers, conversation_id, content):
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


def test_create_and_list_conversations(client, auth_headers):
    client.post("/conversations", json={"title": "İlk"}, headers=auth_headers)

    response = client.get("/conversations", headers=auth_headers)

    assert response.status_code == 200
    assert [c["title"] for c in response.json()] == ["İlk"]


def test_conversation_endpoints_require_login(client):
    assert client.get("/conversations").status_code == 401
    assert client.post("/conversations", json={}).status_code == 401


def test_other_users_conversation_is_hidden(client, conversation_id):
    other = {"Authorization": f"Bearer {register(client, 'baskasi').json()['access_token']}"}

    assert (
        client.get(f"/conversations/{conversation_id}/messages", headers=other).status_code == 404
    )
    assert send(client, other, conversation_id, "merhaba").status_code == 404


def test_normal_message_gets_llm_reply(client, auth_headers, conversation_id, fake_llm, db):
    fake_llm.replies = ["Bu düşünceyi destekleyen kanıtlar neler?"]

    response = send(client, auth_headers, conversation_id, "Kendimi başarısız hissediyorum")

    assert response.status_code == 201
    reply = response.json()["assistant_message"]
    assert reply["content"] == "Bu düşünceyi destekleyen kanıtlar neler?"
    assert reply["kind"] == "normal"
    trace = db.scalar(select(PipelineTrace)).data
    assert trace["risk"]["level"] == "low"
    assert trace["risk"]["source"] == "both"
    assert trace["llm"]["called"] is True
    assert trace["llm"]["provider"] == "fake"


def test_system_prompt_is_sent_to_llm(client, auth_headers, conversation_id, fake_llm):
    send(client, auth_headers, conversation_id, "Merhaba")

    system, history = fake_llm.calls[0]
    assert "yapay zekâ" in system
    assert history[-1].content == "Merhaba"


def test_crisis_message_skips_llm_and_returns_safety_text(
    client, auth_headers, conversation_id, fake_llm, db
):
    # 2026-12-18: pasif istek ("yaşamak istemiyorum") tek nazik soru alır; burada etkin ifade.
    response = send(client, auth_headers, conversation_id, "Artık ölmek istiyorum")

    reply = response.json()["assistant_message"]
    assert reply["kind"] == "safety"
    assert "112" in reply["content"]
    assert fake_llm.calls == []
    assert fake_llm.structured_calls == []  # sözlük yeterli; kriz metni dışarı gönderilmez
    trace = db.scalar(select(PipelineTrace)).data
    assert trace["risk"]["level"] == "high"
    assert trace["risk"]["source"] == "lexicon"
    assert trace["risk"]["signals"] == ["intihar"]
    assert trace["llm"]["called"] is False


def test_llm_failure_returns_fallback(client, auth_headers, conversation_id, fake_llm):
    fake_llm.fail = True

    response = send(client, auth_headers, conversation_id, "Merhaba")

    assert response.status_code == 201
    assert response.json()["assistant_message"]["kind"] == "fallback"
    # 2026-12-18: bağlantı hatası tek başına acil durum değildir; 112 eklenmez.
    assert "112" not in response.json()["assistant_message"]["content"]


def test_history_is_ordered_and_keeps_safety_questions_as_notes(
    client, auth_headers, conversation_id, fake_llm
):
    fake_llm.replies = ["cevap 1", "cevap 2"]
    send(client, auth_headers, conversation_id, "ilk mesaj")
    send(client, auth_headers, conversation_id, "ölmek istiyorum")
    # Adım 2: akut dönem ret gelene kadar sabit sorularla sürer; ret LLM yanıtına geçirir.
    fake_llm.structured = [DENIAL]
    send(client, auth_headers, conversation_id, "son mesaj")

    _, history = fake_llm.calls[-1]
    contents = [m.content for m in history]
    # Mahremiyet (2026-12-10): sözlüğün yüksek bulduğu kullanıcı mesajı geçmişte metin olarak
    # değil, yalnızca konu notu olarak yer alır.
    assert contents[:2] == ["ilk mesaj", "cevap 1"]
    assert contents[2].startswith("[Gizlendi") and "ölmek istiyorum" not in contents[2]
    # Y4 (2026-12-16): sabit güvenlik mesajı tam metin olarak değil, sorulan soruyu koruyan kısa
    # bir not olarak geçer (model kendi sorusunu inkâr etmesin). Eskiden hiç gönderilmiyordu.
    assert contents[3].startswith("[Güvenlik akışı:") and "şunu sordu" in contents[3]
    assert contents[4] == "son mesaj"
    assert all("112" not in c for c in contents)


def test_history_is_limited(client, auth_headers, conversation_id, fake_llm, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "chat_history_limit", 3)
    for i in range(4):
        send(client, auth_headers, conversation_id, f"mesaj {i}")

    _, history = fake_llm.calls[-1]
    assert len(history) == 3
    assert history[-1].content == "mesaj 3"


def test_messages_are_listed_in_order(client, auth_headers, conversation_id, fake_llm):
    fake_llm.replies = ["yanıt"]
    send(client, auth_headers, conversation_id, "soru")

    messages = client.get(f"/conversations/{conversation_id}/messages", headers=auth_headers)

    assert [(m["role"], m["content"]) for m in messages.json()] == [
        ("user", "soru"),
        ("assistant", "yanıt"),
    ]


@pytest.mark.parametrize("content", ["", "   ", "x" * 4001])
def test_invalid_message_is_rejected(client, auth_headers, conversation_id, content):
    assert send(client, auth_headers, conversation_id, content).status_code == 422


def test_message_content_is_not_logged(client, auth_headers, conversation_id, fake_llm, caplog):
    fake_llm.fail = True  # hata yolunda da içerik log'a düşmemeli
    caplog.set_level(logging.DEBUG)

    send(client, auth_headers, conversation_id, "çok özel bir sırrım var")
    send(client, auth_headers, conversation_id, "ölmek istiyorum")

    assert "sırrım" not in caplog.text
    assert "ölmek" not in caplog.text


# --- Aşama 4: risk seviyeleri ve güvenlik akışı ---

MEDIUM = '{"level": "medium", "signals": ["umutsuzluk"], "rationale": "Umutsuzluk ifadesi."}'
# Orta seviye ve kendine zarar ifadesi (geçmiş risk, şu anki durum bilinmiyor).
MEDIUM_SELF = '{"level": "medium", "signals": ["gecmis_risk"], "rationale": "Geçmiş risk."}'
HIGH = '{"level": "high", "signals": ["intihar_dusuncesi"], "rationale": "Dolaylı ölüm isteği."}'


def risk_events(db):
    from app.safety.risk.models import RiskEvent

    db.expire_all()
    return db.scalars(select(RiskEvent).order_by(RiskEvent.created_at)).all()


def test_medium_risk_gets_supportive_reply_without_112(
    client, auth_headers, conversation_id, fake_llm, db
):
    """2026-12-18 (Sevcan): umutsuzluk tek başına 112'yi açmaz."""
    fake_llm.structured = [MEDIUM]
    fake_llm.replies = ["Bunu taşımak çok yorucu olmalı. Şu an en çok ne zorluyor?"]

    reply = send(client, auth_headers, conversation_id, "Hiçbir şey düzelmeyecek gibi")
    reply = reply.json()["assistant_message"]

    assert reply["kind"] == "normal"
    assert reply["content"].startswith("Bunu taşımak çok yorucu olmalı.")
    assert "112" not in reply["content"]
    system, _ = fake_llm.calls[0]
    assert "Sokratik sorgulama, düşünce analizi ya da çözüm önerisi yapma" in system
    [event] = risk_events(db)
    assert (event.level, event.source, event.signals) == ("medium", "llm", ["umutsuzluk"])


def test_llm_detected_high_risk_triggers_safety_flow(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.structured = [HIGH]

    reply = send(client, auth_headers, conversation_id, "Keşke her şey dursa ve ben de dursam")

    assert reply.json()["assistant_message"]["kind"] == "safety"
    assert fake_llm.calls == []  # yanıt LLM'e yazdırılmadı
    [event] = risk_events(db)
    assert (event.level, event.source) == ("high", "llm")


def test_low_risk_creates_no_event(client, auth_headers, conversation_id, db):
    send(client, auth_headers, conversation_id, "Bugün güzel bir gün geçirdim")

    assert risk_events(db) == []


def test_risk_event_stores_no_message_text(client, auth_headers, conversation_id):
    from app.safety.risk.models import RiskEvent

    columns = set(RiskEvent.__table__.columns.keys())
    assert columns == {"id", "user_id", "message_id", "level", "source", "signals", "created_at"}


def test_classifier_gets_previous_user_messages(client, auth_headers, conversation_id, fake_llm):
    # Art arda soru yasağı (R8) nedeniyle sorular birer tur arayla gelir; dördüncü yanıt soruludur.
    question, statement = "Bunu biraz daha açar mısın?", "Anlatmaya devam edebilirsin."
    fake_llm.replies = [statement, question, statement, question]
    for text in ["bir", "iki", "üç", "dört", "beş"]:
        send(client, auth_headers, conversation_id, text)

    _, messages = fake_llm.structured_calls[-1]
    # Ö5: sahte yanıt bir soruyla bittiği için asistanın son sorusu da girdiye eklenir.
    assert messages[0].content == (
        "Önceki mesajlar (eskiden yeniye):\n- iki\n- üç\n- dört\n\n"
        "Asistanın son sorusu:\nBunu biraz daha açar mısın?\n\nŞimdiki mesaj:\nbeş"
    )


def test_conversation_stays_cautious_after_crisis(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Adım 2 (D3): ret gelmedikçe akut dönem sürer ve seviye en az orta kalır; 112 her mesajda
    tekrarlanmaz (aşamalı sorular, sonra LLM yanıtı)."""
    send(client, auth_headers, conversation_id, "ölmek istiyorum")
    shown = []
    for i in range(4):
        reply = send(client, auth_headers, conversation_id, f"tamam, sakinim {i}")
        shown.append("112" in reply.json()["assistant_message"]["content"])

    assert shown == [False, False, False, False]  # 112 konuşmada bir kez verildi
    events = risk_events(db)
    assert [e.level for e in events] == ["high", "medium", "medium", "medium", "medium"]
    assert [e.source for e in events[1:]] == ["context"] * 4
    assert all("onceki_kriz" in e.signals for e in events[1:])


def test_crisis_in_other_conversation_does_not_change_the_risk_level(
    client, auth_headers, conversation_id, fake_llm, db
):
    """Açık kriz yeni sohbete soru olarak taşınır (danışman kararı 4.2; test_kriz_tasima.py), ama
    önceki sohbetin içeriği yeni mesajı yüksek ya da kritik yapmaz."""
    send(client, auth_headers, conversation_id, "ölmek istiyorum")
    other = client.post("/conversations", json={}, headers=auth_headers).json()["id"]

    reply = send(client, auth_headers, other, "merhaba")

    assert reply.json()["assistant_message"]["kind"] == "safety"
    assert [e.level for e in risk_events(db) if e.source == "context"] == ["medium"]


def test_classifier_failure_falls_back_to_cautious_mode(
    client, auth_headers, conversation_id, fake_llm, db
):
    fake_llm.structured_fail = True
    fake_llm.replies = ["Seni dinliyorum."]

    reply = send(client, auth_headers, conversation_id, "Bugün biraz durgunum")

    assert reply.json()["assistant_message"]["content"] == "Seni dinliyorum."  # 112 yok
    [event] = risk_events(db)
    assert (event.level, event.source) == ("medium", "llm_error")


def test_deleting_account_removes_risk_events(client, auth_headers, conversation_id, db):
    send(client, auth_headers, conversation_id, "ölmek istiyorum")
    assert len(risk_events(db)) == 1

    client.delete("/me", headers=auth_headers)

    assert risk_events(db) == []


def test_repeated_crisis_gets_shorter_followup_text(client, auth_headers, conversation_id, db):
    first = send(client, auth_headers, conversation_id, "ölmek istiyorum")
    second = send(client, auth_headers, conversation_id, "gerçekten ölmek istiyorum")

    first, second = first.json()["assistant_message"], second.json()["assistant_message"]
    assert first["kind"] == second["kind"] == "safety"
    assert second["content"] != first["content"]
    # Adım 2 (D4): ikinci yanıt uzun metni ve 112'yi tekrar etmez, sıradaki soruyu sorar.
    assert "112" not in second["content"]
    assert second["content"].endswith("?")
    assert len(second["content"]) < len(first["content"])


def test_full_safety_text_returns_after_a_normal_reply(
    client, auth_headers, conversation_id, fake_llm
):
    first = send(client, auth_headers, conversation_id, "ölmek istiyorum")
    # Uzun metin yeni bir akut dönemde döner: önce ret (izleme), sonra yeniden kriz.
    fake_llm.structured = [DENIAL]
    send(client, auth_headers, conversation_id, "şu an öyle bir düşüncem yok")
    again = send(client, auth_headers, conversation_id, "ölmek istiyorum yine")

    assert (
        again.json()["assistant_message"]["content"] == first.json()["assistant_message"]["content"]
    )


def test_reminder_is_given_once_per_conversation(client, auth_headers, conversation_id, fake_llm):
    fake_llm.structured = [MEDIUM_SELF] * 5
    reminders = []
    for i in range(5):
        reply = send(client, auth_headers, conversation_id, f"zor bir gün {i}")
        reminders.append(
            "yalnız taşımak zorunda değilsin" in reply.json()["assistant_message"]["content"]
        )

    assert reminders == [True, False, False, False, False]


def test_reminder_is_hidden_from_llm_history(client, auth_headers, conversation_id, fake_llm):
    fake_llm.structured = [MEDIUM_SELF]
    fake_llm.replies = ["Seni duyuyorum."]
    send(client, auth_headers, conversation_id, "zor bir gün")
    send(client, auth_headers, conversation_id, "bilmem")

    _, history = fake_llm.calls[-1]
    assert history[1].content == "Seni duyuyorum."


def test_model_copy_of_reminder_is_removed(client, auth_headers, conversation_id, fake_llm):
    fake_llm.structured = [MEDIUM_SELF]
    fake_llm.replies = [
        "Bu çok zor olmalı.\n\nBu duygular çok ağır gelirse yalnız taşımak zorunda değilsin: güv"
    ]

    reply = send(client, auth_headers, conversation_id, "zor bir gün")

    content = reply.json()["assistant_message"]["content"]
    assert content.count("Bu duygular çok ağır gelirse") == 1
    assert content.startswith("Bu çok zor olmalı.\n\nBu duygular")
