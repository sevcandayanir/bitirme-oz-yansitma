"""Konuşma ve mesaj tabloları."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utc_now


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("safety_state IN ('normal', 'akut', 'izleme')", name="safety_state"),
        CheckConstraint(
            "bdt_phase IN ('anlama', 'onay', 'dusunce', 'inceleme', 'adim')", name="bdt_phase"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    # Dinleme modu (Aşama 6 revizyonu): kullanıcı analiz istemediğini söyleyince açılır, açıkça
    # analize izin verene kadar sürer. Güvenlik değerlendirmesini etkilemez.
    listening_mode: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Güvenlik durumu (Adım 2, D3): normal -> akut -> izleme -> normal.
    #   akut:   yüksek/kritik risk ifadesi geldi; kullanıcı mevcut tehlikeyi açıkça reddedene kadar
    #           sürer (süre dolması tek başına bitirmez).
    #   izleme: kullanıcı mevcut tehlikeyi reddetti; her mesaj yeniden değerlendirilir, yeni bir
    #           işaret gelirse hemen akuta döner. Art arda SAFETY_QUIET_LIMIT mesaj işaret yoksa
    #           normale döner.
    # safety_step: bu akut dönemde sorulan değerlendirme sorusu sayısı (aşamalı sorular).
    # past_risk: konuşmada geçmiş ya da önceki risk bilgisi; konuşma boyunca unutulmaz.
    safety_state: Mapped[str] = mapped_column(String(20), default="normal", server_default="normal")
    safety_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    safety_quiet: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    past_risk: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # BDT esinli yansıtma adımı (PR A, 2026-12-18; app/strategy/bdt_flow.py):
    # anlama -> onay -> dusunce -> inceleme -> adim. bdt_turns: adımdaki mesaj sayacı.
    # bdt_asked: son yanıt bu adımın şablonuyla mı yazıldı (geçişler yalnızca o zaman yapılır).
    bdt_phase: Mapped[str] = mapped_column(String(20), default="anlama", server_default="anlama")
    bdt_turns: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bdt_asked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Konuşma notu (app/strategy/note.py): tercihler, itirazlar, açık kalan konu. Metin içermez,
    # yeni sohbete taşınmaz.
    note: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'"))
    # PR B: bu konuşma sohbetler arası özete katıldı mı (her konuşma en fazla bir kez özetlenir).
    summarized: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        CheckConstraint("kind IN ('normal', 'safety', 'fallback', 'limit')", name="kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    # normal: olağan mesaj, safety: güvenlik akışı metni,
    # fallback: LLM'e ulaşılamadığında gösterilen yedek metin,
    # limit: günlük sohbet hakkı dolunca gösterilen sabit kapanış metni (LLM'e gönderilmez)
    kind: Mapped[str] = mapped_column(String(20), default="normal", server_default="normal")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
