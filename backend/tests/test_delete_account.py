"""Hesap silme: kullanıcının hiçbir verisi kalmamalı, başka kullanıcılar etkilenmemeli."""

from sqlalchemy import func, select

from app.chat.models import Conversation, Message
from app.orchestrator.models import PipelineTrace
from app.users.models import Consent, Profile, User
from tests.conftest import register


def add_chat_data(db, nickname: str) -> None:
    """Aşama 2 gelmeden, silmenin konuşma verilerine de uzandığını sınamak için örnek veri."""
    user = db.scalar(select(User).where(User.nickname == nickname))
    conversation = Conversation(user_id=user.id, title="Deneme")
    db.add(conversation)
    db.flush()
    message = Message(conversation_id=conversation.id, role="assistant", content="Merhaba")
    db.add(message)
    db.flush()
    db.add(PipelineTrace(message_id=message.id, data={"risk": "dusuk"}))
    db.commit()


def count(db, model, **filters) -> int:
    query = select(func.count()).select_from(model)
    for field, value in filters.items():
        query = query.where(getattr(model, field) == value)
    return db.scalar(query)


def test_delete_me_removes_every_record_of_the_user(client, db):
    token = register(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    client.put("/me/profile", json={"age_range": "18-24"}, headers=headers)
    add_chat_data(db, "mavi_kus")

    response = client.delete("/me", headers=headers)

    assert response.status_code == 204
    db.expire_all()
    for model in (User, Profile, Consent, Conversation, Message, PipelineTrace):
        assert count(db, model) == 0, model.__tablename__


def test_token_stops_working_after_delete(client):
    headers = {"Authorization": f"Bearer {register(client).json()['access_token']}"}

    client.delete("/me", headers=headers)

    assert client.get("/me", headers=headers).status_code == 401


def test_delete_does_not_touch_other_users(client, db):
    keep = {"Authorization": f"Bearer {register(client, 'kalan').json()['access_token']}"}
    gone = {"Authorization": f"Bearer {register(client, 'giden').json()['access_token']}"}
    client.put("/me/profile", json={"age_range": "35-44"}, headers=keep)
    add_chat_data(db, "kalan")

    client.delete("/me", headers=gone)

    db.expire_all()
    assert count(db, User) == 1
    assert client.get("/me/profile", headers=keep).json()["age_range"] == "35-44"
    assert count(db, Message) == 1


def test_nickname_can_be_reused_after_delete(client):
    headers = {"Authorization": f"Bearer {register(client).json()['access_token']}"}
    client.delete("/me", headers=headers)

    assert register(client).status_code == 201
