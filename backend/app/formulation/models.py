"""Vaka formülasyonu tabloları (F1, gözlem modu; plan: "Vaka formülasyonu katmanı planı").

Her konuşmanın tanısız bir çalışma notu olur: sorun listesi, sorun başına durum-düşünce-duygu-
davranış döngüsü, hedef ve (F3'te) kullanıcının seçtiği deneme. Olası mekanizmalar ayrı bir
tabloda değil, mevcut hipotez tablosunda (app/strategy/models.py) kalır.

- `formulations`: konuşma başına tek satır. Etkin sorun ve plan alanları (teknik, adım, adım
  sayacı). F1'de teknik ve adım boştur; F2 doldurur.
- `formulation_items`: her öğe bir satır. Metin en fazla 120 karakterdir ve kullanıcının kendi
  sözüne yakındır; tanı etiketi hiçbir zaman yazılmaz (app/formulation/update.py süzer).

Konuşma silinince ikisi de CASCADE ile silinir. Değişiklik geçmişi ayrı bir olay tablosunda
değil, her turun karar izinde (trace["formulation"]["changes"]) tutulur.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utc_now

KINDS = ("sorun", "dongu", "hedef", "deneme")
# Türe göre geçerli durumlar (birleşimi CHECK kısıtındadır; tür-durum eşleşmesini kod denetler).
KIND_STATUSES = {
    "sorun": ("onerildi", "onaylandi", "reddedildi", "kapandi"),
    "dongu": ("taslak", "onaylandi", "reddedildi"),
    "hedef": ("onerildi", "onaylandi"),
    "deneme": ("secildi", "konusuldu", "cevap_yok"),
}
STATUSES = tuple(dict.fromkeys(s for statuses in KIND_STATUSES.values() for s in statuses))
TEXT_LIMIT = 120


class FormulationItem(Base):
    __tablename__ = "formulation_items"
    __table_args__ = (
        CheckConstraint(f"kind IN {KINDS}", name="kind"),
        CheckConstraint(f"status IN {STATUSES}", name="status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))
    # Döngü, hedef ve deneme bir soruna bağlıdır; sorun silinirse onlar da silinir.
    problem_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("formulation_items.id", ondelete="CASCADE"), nullable=True
    )
    text: Mapped[str | None] = mapped_column(String(TEXT_LIMIT), nullable=True)
    # Türe özgü alanlar (ör. döngüde durum, düşünce, duygular, davranış; sorunda konu).
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20))
    # Dayanak: öğenin ilk yazıldığı kullanıcı mesajı.
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE")
    )
    # Durumu ya da içeriği en son değiştiren kullanıcı mesajı.
    status_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Formulation(Base):
    __tablename__ = "formulations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), unique=True
    )
    active_problem_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("formulation_items.id", ondelete="SET NULL"), nullable=True
    )
    # Plan (F2): seçilen teknik, adım ve adımdaki tur sayısı. F1'de boş kalır.
    technique: Mapped[str | None] = mapped_column(String(30), nullable=True)
    step: Mapped[str | None] = mapped_column(String(30), nullable=True)
    step_turns: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
