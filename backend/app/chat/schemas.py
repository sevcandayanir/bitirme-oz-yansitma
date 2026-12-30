import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.usage.schemas import UsageResponse


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    # Girişte gönderilir: son sohbet boşsa ya da orada kapanmamış bir kriz varsa o sohbet döner.
    on_login: bool = False


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str | None
    created_at: datetime


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

    @field_validator("content")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Mesaj boş olamaz.")
        return value


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    kind: str
    created_at: datetime


class ExchangeResponse(BaseModel):
    user_message: MessageResponse
    assistant_message: MessageResponse
    usage: UsageResponse
