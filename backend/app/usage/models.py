"""Günlük kullanım sayacı tablosu.

Mesajlardan hesaplanmaz, ayrı tutulur: sohbet silindiğinde günlük hak sıfırlanmasın. Yalnızca
sayaç ve zaman bilgisi içerir, mesaj içeriği içermez. Kullanıcı başına tek satır vardır; yeni
dönem başlayınca eskisinin üzerine yazılır, kullanım geçmişi tutulmaz (veri minimizasyonu).
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class DailyUsage(Base):
    __tablename__ = "daily_usage"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # 24 saatlik dönem, o dönemin ilk mesajıyla başlar.
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    active_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    messages: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
