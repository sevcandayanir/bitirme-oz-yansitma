"""Yeni sohbetin karşılaması: önceki sohbeti hatırladığını gösteren tek hafif soru.

Kararlar: Sevcan 2026-12-28 (hatırladığını göster, travmayı hatırlatma), danışman karar 4.2
("en son ...dan bahsetmiştin, şu an durum ne, yoksa başka bir şey mi konuşmak istersin").

- Konunun adı yalnızca kullanıcı kısa notu açtıysa anılır. Not kapalıyken LLM çağrılmaz ve konu
  adı kullanılmaz; karşılama yalnızca daha önce konuşulduğunu belli eder.
- Kapanmamış kriz varsa karşılama yerine onaylı güvenlik sorusu gelir (app/safety/carryover.py).
- Önceki sohbette yüksek/kritik risk, izlenen bir kriz veya kullanıcının gördüğü
  şiddet varsa karşılama yazılmaz; arayüz nötr "Merhaba, bugün nasılsın?" metnini gösterir.
- Cümleler sabittir; LLM yalnızca konu adını verir ve o da süzülür (app/memory/summary.py).
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.models import Conversation, Message
from app.memory.summary import last_real_conversation
from app.orchestrator.models import PipelineTrace
from app.safety.risk.models import RiskEvent
from app.users.models import Profile

KIND = "greeting"

TOPIC_GREETINGS = (
    "Tekrar merhaba. Geçen sefer {topic} hakkında konuşmuştuk. Şimdi durum nasıl, yoksa bugün"
    " başka bir şeyden mi söz edelim?",
    "Merhaba. En son {topic} hakkında konuşmuştuk. O günden beri neler değişti, yoksa bugün"
    " aklında başka bir şey mi var?",
)
GENERAL_GREETINGS = (
    "Tekrar merhaba. Son konuşmamızdan bu yana nasıl gidiyor?",
    "Merhaba. Geçen seferden beri neler oldu?",
    "Tekrar merhaba. Kaldığımız yerden mi devam edelim, yoksa bugün başka bir şey mi var?",
)


def _sensitive(db: Session, conversation: Conversation) -> bool:
    if conversation.safety_state != "normal" or conversation.past_risk:
        return True
    severe = (
        select(RiskEvent.id)
        .join(Message, Message.id == RiskEvent.message_id)
        .where(
            Message.conversation_id == conversation.id,
            RiskEvent.level.in_(("high", "critical")),
        )
    )
    # Geçmişte kalmış şiddet risk olayı açmaz, yalnızca karar izinde görünür.
    violence = (
        select(PipelineTrace.id)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(
            Message.conversation_id == conversation.id,
            PipelineTrace.data["victim"]["active"].as_boolean().is_(True),
        )
    )
    return any(db.scalar(query.limit(1)) is not None for query in (severe, violence))


def greeting_for(db: Session, user_id: uuid.UUID) -> str | None:
    """Yeni sohbetin ilk mesajı; hatırlatılacak uygun bir sohbet yoksa None."""
    previous = last_real_conversation(db, user_id)
    if previous is None or _sensitive(db, previous):
        return None
    profile = db.get(Profile, user_id)
    topic = previous.topic if profile is not None and profile.memory_opt_in else None
    # Aynı cümle art arda gelmesin diye sırayla kullanılır.
    shown = db.scalar(
        select(func.count(Message.id))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.user_id == user_id, Message.kind == KIND)
    )
    options = TOPIC_GREETINGS if topic else GENERAL_GREETINGS
    return options[shown % len(options)].format(topic=topic)


def forget_topics(db: Session, user_id: uuid.UUID) -> None:
    """Not silinince ya da değişince konu adları da silinir; eski karşılamalar konusuz kalır."""
    own = select(Conversation.id).where(Conversation.user_id == user_id)
    for conversation in db.scalars(
        select(Conversation).where(Conversation.user_id == user_id, Conversation.topic.is_not(None))
    ):
        conversation.topic = None
    for message in db.scalars(
        select(Message).where(Message.conversation_id.in_(own), Message.kind == KIND)
    ):
        if message.content not in GENERAL_GREETINGS:
            message.content = GENERAL_GREETINGS[0]
