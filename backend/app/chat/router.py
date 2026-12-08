"""Konuşma ve mesaj uç noktaları."""

import uuid
from typing import Annotated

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
from app.llm.base import LLMClient
from app.llm.factory import get_llm
from app.orchestrator.pipeline import handle_message
from app.users.deps import CurrentUser, DbSession

router = APIRouter(prefix="/conversations", tags=["sohbet"])

LLM = Annotated[LLMClient, Depends(get_llm)]


def get_own_conversation(db: DbSession, user: CurrentUser, conversation_id: uuid.UUID):
    """Konuşma yoksa veya başka kullanıcınınsa 404 döner (varlığını da açık etmez)."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Konuşma bulunamadı.")
    return conversation


OwnConversation = Annotated[Conversation, Depends(get_own_conversation)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: ConversationCreate, user: CurrentUser, db: DbSession
) -> ConversationResponse:
    conversation = Conversation(user_id=user.id, title=body.title)
    db.add(conversation)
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
    exchange = handle_message(db, conversation, body.content, llm)
    return ExchangeResponse(
        user_message=MessageResponse.model_validate(exchange.user_message),
        assistant_message=MessageResponse.model_validate(exchange.assistant_message),
    )
