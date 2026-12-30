"""Konuşma ve mesaj uç noktaları."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.chat.models import Conversation, Message
from app.chat.schemas import (
    ConversationCreate,
    ConversationResponse,
    ExchangeResponse,
    MessageCreate,
    MessageResponse,
)
from app.core.config import get_settings
from app.llm.base import LLMClient
from app.llm.factory import get_llm
from app.memory.greeting import KIND, forget_topics, greeting_for
from app.memory.summary import summarize_previous
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.safety import carryover
from app.usage.schemas import UsageResponse
from app.usage.service import get_status, register_message
from app.users.deps import CurrentUser, DbSession
from app.users.models import Profile

router = APIRouter(prefix="/conversations", tags=["sohbet"])

LLM = Annotated[LLMClient, Depends(get_llm)]


def get_own_conversation(db: DbSession, user: CurrentUser, conversation_id: uuid.UUID):
    """Konuşma yoksa veya başka kullanıcınınsa 404 döner (varlığını da açık etmez)."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Konuşma bulunamadı.")
    return conversation


def has_user_message(db: DbSession, conversation: Conversation) -> bool:
    found = db.scalar(
        select(Message.id)
        .where(Message.conversation_id == conversation.id, Message.role == "user")
        .limit(1)
    )
    return found is not None


OwnConversation = Annotated[Conversation, Depends(get_own_conversation)]


@router.get("/demo-mode", tags=["demo"])
def demo_mode(_: CurrentUser) -> dict[str, bool]:
    """Arayüz, süreç panelini göstermeden önce bunu sorar."""
    return {"demo_mode": get_settings().demo_mode}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: ConversationCreate, user: CurrentUser, db: DbSession, llm: LLM
) -> ConversationResponse:
    crises = carryover.open_crises(db, user.id)
    if body.on_login:
        latest = db.scalar(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
        if latest is not None and not has_user_message(db, latest):
            # Boş sohbetten sonra başka sohbette kriz başladıysa hafif karşılama gösterilmez.
            if latest.safety_state == "akut" or not crises:
                return ConversationResponse.model_validate(latest)
    # PR B: kullanıcı onay verdiyse önceki konuşma kısa özete eklenir (hata akışı durdurmaz).
    summarize_previous(db, user.id, llm)
    conversation = Conversation(user_id=user.id, title=body.title)
    db.add(conversation)
    db.flush()
    if crises:
        carryover.start(db, conversation, crises)
    elif greeting := greeting_for(db, user.id):
        db.add(
            Message(conversation_id=conversation.id, role="assistant", content=greeting, kind=KIND)
        )
    db.commit()
    return ConversationResponse.model_validate(conversation)


@router.get("")
def list_conversations(user: CurrentUser, db: DbSession) -> list[ConversationResponse]:
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc())
    )
    return [ConversationResponse.model_validate(c) for c in rows]


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation: OwnConversation, db: DbSession) -> None:
    """Konuşmayı ve bağlı tüm kayıtlarını (mesajlar, karar izleri, risk olayları) siler.

    Konuşma özete katıldıysa özet de silinir: hangi cümlenin bu konuşmadan geldiği ayrılamaz."""
    if conversation.summarized:
        profile = db.get(Profile, conversation.user_id)
        if profile is not None:
            profile.memory_summary = None
        forget_topics(db, conversation.user_id)
    db.delete(conversation)
    db.commit()


@router.get("/{conversation_id}/messages")
def list_messages(conversation: OwnConversation, db: DbSession) -> list[MessageResponse]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at)
    )
    return [MessageResponse.model_validate(m) for m in rows]


@router.post("/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
def send_message(
    body: MessageCreate, conversation: OwnConversation, db: DbSession, llm: LLM
) -> ExchangeResponse:
    # Hak dolsa da mesaj reddedilmez: risk değerlendirmesi ve kriz akışı her zaman çalışır.
    usage = register_message(db, conversation.user_id)
    exchange = handle_message(
        db,
        conversation,
        body.content,
        llm,
        limited=usage.limited,
        closing_soon=usage.closing_soon,
    )
    return ExchangeResponse(
        user_message=MessageResponse.model_validate(exchange.user_message),
        assistant_message=MessageResponse.model_validate(exchange.assistant_message),
        usage=UsageResponse.model_validate(get_status(db, conversation.user_id)),
    )


@router.get("/{conversation_id}/messages/{message_id}/trace", tags=["demo"])
def message_trace(
    message_id: uuid.UUID, conversation: OwnConversation, db: DbSession
) -> dict[str, Any]:
    """Bir asistan mesajının karar izi (süreç paneli). Yalnızca DEMO_MODE açıkken vardır."""
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    trace = db.scalar(
        select(PipelineTrace)
        .join(Message, Message.id == PipelineTrace.message_id)
        .where(Message.id == message_id, Message.conversation_id == conversation.id)
    )
    if trace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bu mesaj için karar izi yok.")
    return trace.data
