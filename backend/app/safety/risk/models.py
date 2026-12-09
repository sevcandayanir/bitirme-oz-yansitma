"""Risk olayları tablosu.

"medium" ve üzeri her değerlendirme kaydedilir. Mesaj metni kopyalanmaz; yalnızca seviye,
kaynak ve sinyal adları tutulur. Konuşma düzeyinde takip (kriz sonrası hemen normale
dönmeme) bu tablodan yapılır.
"""

import uuid
from datetime import datetime

from sqlalchemy import ARRAY, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utc_now


class RiskEvent(Base):
    __tablename__ = "risk_events"
    __table_args__ = (
        CheckConstraint("level IN ('low', 'medium', 'high', 'critical')", name="level"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), unique=True
    )
    level: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20))
    signals: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
