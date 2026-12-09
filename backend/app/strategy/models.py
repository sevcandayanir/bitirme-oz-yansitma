"""Hipotez tablosu (Aşama 6 revizyonu).

Analizin önerdiği olası psikolojik mekanizmalar (ör. sosyal karşılaştırma) konuşma boyunca
burada izlenir. Her hipotez hangi kullanıcı mesajına dayandığını (dayanak mesajı) ve kullanıcının
onu doğrulayıp doğrulamadığını tutar. Mesaj metni kopyalanmaz; yalnızca etiketler tutulur.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utc_now

STATUSES = ("dogrulanmamis", "dogrulandi", "reddedildi")


class Hypothesis(Base):
    __tablename__ = "hypotheses"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES}", name="status"),
        # Bir konuşmada her mekanizma için tek kayıt: durum güncellenir, kopyası açılmaz.
        UniqueConstraint("conversation_id", "mechanism"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # Dayanak: hipotezin ilk önerildiği kullanıcı mesajı.
    source_message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE")
    )
    mechanism: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="dogrulanmamis")
    # Hipotezi doğrulatmak için soru soran son asistan mesajı; cevap gelince boşaltılır.
    asked_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    # Durumu değiştiren kullanıcı mesajı (doğrulama ya da ret).
    status_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


EVENTS = ("onerildi", "soruldu", "cevap", "ret", "yok_sayildi")


class HypothesisEvent(Base):
    """Hipotezin denetim kaydı: her öneri, soru, cevap ve durum değişikliği bir satırdır.

    `message_id` olayın gerçekleştiği mesajdır (öneri ve cevapta kullanıcı mesajı, soruda
    asistan mesajı). Cevaplarda `related_message_id` soruyu soran asistan mesajını gösterir;
    böylece "hangi soruya hangi cevap" ilişkisi kayıt altındadır. Metin tutulmaz.
    """

    __tablename__ = "hypothesis_events"
    __table_args__ = (CheckConstraint(f"event IN {EVENTS}", name="event"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="CASCADE"), index=True
    )
    event: Mapped[str] = mapped_column(String(20))
    # Cevap olaylarında: acik_kabul, belirsiz_kabul, ret, yanit_yok
    answer: Mapped[str | None] = mapped_column(String(20), nullable=True)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=True
    )
    related_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
