"""Karar izi tablosu.

Her asistan mesajı için risk, etik, analiz ve strateji kararları burada JSON olarak tutulur.
Bu kayıt "sistem neden böyle yanıt verdi?" sorusunun cevabıdır. Aşama 2 ve 7'de doldurulur.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utc_now


class PipelineTrace(Base):
    __tablename__ = "pipeline_traces"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), unique=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
