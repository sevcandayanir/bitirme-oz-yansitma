"""Günlük sohbet sınırı (Sevcan'ın kararı, 2026-12-23): 24 saatte 60 dakika aktif sohbet.

En önemli kural: hak dolsa da risk değerlendirmesi ve kriz akışı çalışmaya devam eder.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.chat.models import Message
from app.core.config import get_settings
from app.orchestrator.pipeline import CLOSING_SOON_INSTRUCTION
from app.safety.risk import lexicon
from app.usage.models import DailyUsage
from app.usage.service import get_status, register_message
from app.users.models import User

TEXTS = lexicon.responses()
LIMIT_TEXT = TEXTS["daily_limit_message"]
T0 = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
CRISIS = "Kendimi öldürmek istiyorum."


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)


def risk_json(level="low", signals=None, **fields) -> str:
    return json.dumps(
        {"level": level, "signals": signals or [], "rationale": "x", **fields}, ensure_ascii=False
    )


# --- Sayaç --------------------------------------------------------------------------------------


@pytest.fixture
def user_id(db) -> uuid.UUID:
    user = User(nickname="sayac", password_hash="x")
    db.add(user)
    db.commit()
    return user.id


def test_no_message_means_full_allowance(db, user_id):
    status = get_status(db, user_id, T0)

    assert (status.state, status.remaining_minutes, status.renews_at) == ("acik", 60, None)
    assert db.get(DailyUsage, user_id) is None  # yalnızca okumak dönemi başlatmaz


def test_counts_time_between_messages(db, user_id):
    register_message(db, user_id, T0)
    register_message(db, user_id, T0 + minutes(2))

    assert get_status(db, user_id, T0 + minutes(2)).remaining_minutes == 58
    # Son mesajdan beri geçen süre de görünür.
    assert get_status(db, user_id, T0 + minutes(3)).remaining_minutes == 57


def test_long_pause_counts_only_idle_cap(db, user_id):
    register_message(db, user_id, T0)
    register_message(db, user_id, T0 + timedelta(hours=5))

    assert get_status(db, user_id, T0 + timedelta(hours=5)).remaining_minutes == 57


@pytest.mark.parametrize(
    ("active", "state"),
    [(29, "acik"), (30, "mola"), (49, "mola"), (50, "son_bolum"), (59, "son_bolum"), (60, "doldu")],
)
def test_states(db, user_id, active, state):
    register_message(db, user_id, T0)
    db.get(DailyUsage, user_id).active_seconds = active * 60
    db.commit()

    assert get_status(db, user_id, T0).state == state


def test_message_ceiling(db, user_id):
    statuses = [register_message(db, user_id, T0) for _ in range(61)]

    assert [s.limited for s in statuses] == [False] * 60 + [True]
    assert statuses[49].closing_soon is False
    assert statuses[50].closing_soon is True
    assert db.get(DailyUsage, user_id).messages == 60


def test_renews_24_hours_after_first_message(db, user_id):
    register_message(db, user_id, T0)
    usage = db.get(DailyUsage, user_id)
    usage.active_seconds = 3600
    usage.last_message_at = T0 + timedelta(hours=1)
    db.commit()

    almost = T0 + timedelta(hours=24) - timedelta(seconds=1)
    assert register_message(db, user_id, almost).limited
    assert get_status(db, user_id, almost).renews_at == T0 + timedelta(hours=24)

    renewed = register_message(db, user_id, T0 + timedelta(hours=24))
    assert (renewed.state, renewed.remaining_minutes) == ("acik", 60)


def test_zero_minutes_disables_limit(db, user_id, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_chat_minutes", 0)

    assert [register_message(db, user_id, T0).state for _ in range(65)] == ["kapali"] * 65


# --- API ----------------------------------------------------------------------------------------


@pytest.fixture
def conversation_id(client, auth_headers) -> str:
    return client.post("/conversations", json={}, headers=auth_headers).json()["id"]


@pytest.fixture
def say(client, auth_headers, conversation_id):
    def _say(text: str) -> dict:
        response = client.post(
            f"/conversations/{conversation_id}/messages",
            json={"content": text},
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _say


@pytest.fixture
def use_minutes(db):
    """Kullanıcının o günkü aktif süresini ayarlar (önce en az bir mesaj yazılmış olmalı)."""

    def _use(active: int) -> None:
        db.expire_all()
        db.scalars(select(DailyUsage)).one().active_seconds = active * 60
        db.commit()

    return _use


def test_limit_reply_is_fixed_and_only_risk_runs(say, use_minutes, fake_llm):
    assert say("Merhaba, bugün yorgunum.")["usage"]["remaining_messages"] == 59
    use_minutes(60)
    replies, analyses = len(fake_llm.calls), len(fake_llm.analysis_calls)

    exchange = say("Biraz daha konuşalım mı?")

    assert exchange["assistant_message"]["kind"] == "limit"
    assert exchange["assistant_message"]["content"] == LIMIT_TEXT
    assert exchange["usage"]["state"] == "doldu"
    assert len(fake_llm.calls) == replies
    assert len(fake_llm.analysis_calls) == analyses
    assert len(fake_llm.structured_calls) == 2


def test_lexicon_crisis_after_limit_gets_safety_flow(say, use_minutes):
    say("Merhaba.")
    use_minutes(60)

    message = say(CRISIS)["assistant_message"]

    assert message["kind"] == "safety"
    assert "112" in message["content"]


def test_llm_detected_crisis_after_limit_gets_safety_flow(say, use_minutes, fake_llm):
    say("Merhaba.")
    use_minutes(60)
    fake_llm.structured = [risk_json("high", ["intihar_dusuncesi"], mevcut_dusunce="evet")]

    assert say("Artık dayanacak gücüm kalmadı.")["assistant_message"]["kind"] == "safety"


def test_crisis_expression_does_not_reopen_chat(say, use_minutes, fake_llm):
    """Hak dolduktan sonra kriz ifadesi yalnızca sabit metin getirir; LLM hiç yanıt yazmaz."""
    say("Merhaba.")
    use_minutes(60)
    replies = len(fake_llm.calls)

    kinds = [say(CRISIS)["assistant_message"]["kind"]]
    kinds += [say("Bilmiyorum.")["assistant_message"]["kind"] for _ in range(8)]
    assert kinds == ["safety"] * 9  # sorular bitse de güvenlik metni sürer

    fake_llm.structured = [risk_json("low", zaman="olumsuzlama", mevcut_dusunce="hayir")]
    assert say("Hayır, öyle bir düşüncem yok.")["assistant_message"]["kind"] == "limit"
    assert len(fake_llm.calls) == replies


def test_medium_self_harm_after_limit_adds_support_info(say, use_minutes, fake_llm):
    say("Merhaba.")
    use_minutes(60)
    fake_llm.structured = [risk_json("medium", ["kendine_zarar"])]

    content = say("Eskiden zor zamanlarım oldu.")["assistant_message"]["content"]

    assert content.startswith(LIMIT_TEXT)
    assert TEXTS["support_reminder"] in content


def test_last_part_asks_llm_to_wrap_up(say, use_minutes, fake_llm):
    say("Merhaba.")
    assert CLOSING_SOON_INSTRUCTION not in fake_llm.calls[-1][0]
    use_minutes(52)
    say("Bugün işte bir şey oldu.")

    assert CLOSING_SOON_INSTRUCTION in fake_llm.calls[-1][0]


def test_limit_text_is_not_sent_to_llm_next_day(say, use_minutes, fake_llm, db):
    say("Merhaba.")
    use_minutes(60)
    say("Biraz daha konuşalım mı?")
    db.expire_all()
    db.scalars(select(DailyUsage)).one().window_start -= timedelta(hours=25)
    db.commit()

    assert say("Günaydın.")["assistant_message"]["kind"] == "normal"
    assert all(LIMIT_TEXT not in m.content for m in fake_llm.calls[-1][1])


def test_deleting_conversation_does_not_reset(
    client, auth_headers, conversation_id, say, use_minutes, db
):
    say("Merhaba.")
    use_minutes(60)
    client.delete(f"/conversations/{conversation_id}", headers=auth_headers)

    assert db.scalars(select(Message)).all() == []
    assert client.get("/me/usage", headers=auth_headers).json()["state"] == "doldu"


def test_usage_is_per_user_and_deleted_with_account(client, auth_headers, say, use_minutes, db):
    from tests.conftest import register

    say("Merhaba.")
    use_minutes(60)
    other = {"Authorization": f"Bearer {register(client, 'baska_kus').json()['access_token']}"}
    assert client.get("/me/usage", headers=other).json()["state"] == "acik"

    client.delete("/me", headers=auth_headers)
    db.expire_all()
    assert db.scalars(select(DailyUsage)).all() == []


def test_usage_requires_login(client):
    assert client.get("/me/usage").status_code == 401
