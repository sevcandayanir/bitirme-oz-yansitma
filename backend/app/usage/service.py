"""Günlük sohbet hakkı: aktif süreyi sayar, hakkın dolup dolmadığını söyler.

Kurallar:
  - Hak, dönemin ilk mesajından 24 saat sonra yenilenir.
  - Aktif süre, art arda gelen kullanıcı mesajlarının arasındaki süredir. Uzun aralar en fazla
    `daily_idle_minutes` sayılır; uygulamayı açık bırakmak hakkı bitirmez.
  - Maliyet için ayrıca bir mesaj üst sınırı vardır. Hangisi önce dolarsa hak biter.
  - Süre sunucuda ölçülür; tarayıcının saatine güvenilmez.

Hak dolunca ne olacağına bu modül karar vermez: risk değerlendirmesi ve kriz akışı sürer
(app/orchestrator/pipeline.py).
"""

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import utc_now
from app.usage.models import DailyUsage

WINDOW = timedelta(hours=24)
# Mesaj sınırına bu kadar kala da "son bölüm" uyarısı verilir.
WARNING_MESSAGES = 10

UsageState = Literal["kapali", "acik", "mola", "son_bolum", "doldu"]


@dataclass(frozen=True)
class UsageStatus:
    state: UsageState
    limit_minutes: int
    break_minutes: int
    remaining_minutes: int
    remaining_messages: int
    renews_at: datetime | None  # dönem henüz başlamadıysa None

    @property
    def limited(self) -> bool:
        return self.state == "doldu"

    @property
    def closing_soon(self) -> bool:
        return self.state == "son_bolum"


def _expired(usage: DailyUsage, now: datetime) -> bool:
    return now >= usage.window_start + WINDOW


def _gap_seconds(usage: DailyUsage, now: datetime, settings: Settings) -> int:
    gap = (now - usage.last_message_at).total_seconds()
    return int(min(max(gap, 0), settings.daily_idle_minutes * 60))


def _status(
    settings: Settings, active_seconds: int, messages: int, renews_at: datetime | None
) -> UsageStatus:
    left = max(settings.daily_chat_minutes * 60 - active_seconds, 0)
    messages_left = max(settings.daily_message_limit - messages, 0)
    state: UsageState
    if settings.daily_chat_minutes <= 0:
        state = "kapali"
    elif left == 0 or messages_left == 0:
        state = "doldu"
    elif left <= settings.daily_warning_minutes * 60 or messages_left <= WARNING_MESSAGES:
        state = "son_bolum"
    elif active_seconds >= settings.daily_break_minutes * 60:
        state = "mola"
    else:
        state = "acik"
    return UsageStatus(
        state=state,
        limit_minutes=settings.daily_chat_minutes,
        break_minutes=settings.daily_break_minutes,
        remaining_minutes=math.ceil(left / 60),
        remaining_messages=messages_left,
        renews_at=renews_at,
    )


def get_status(db: Session, user_id: uuid.UUID, now: datetime | None = None) -> UsageStatus:
    """Şu anki durum. Hiçbir şey yazmaz; son mesajdan beri geçen süreyi de hesaba katar."""
    settings = get_settings()
    now = now or utc_now()
    usage = db.get(DailyUsage, user_id, populate_existing=True)
    if usage is None or _expired(usage, now):
        return _status(settings, 0, 0, None)
    active = usage.active_seconds + _gap_seconds(usage, now, settings)
    return _status(settings, active, usage.messages, usage.window_start + WINDOW)


def register_message(db: Session, user_id: uuid.UUID, now: datetime | None = None) -> UsageStatus:
    """Gelen kullanıcı mesajını sayaca işler ve mesajdan ÖNCEKİ hakkın durumunu döndürür.

    Dönen durum "doldu" ise bu mesaj sınırın dışındadır ve sayaca yazılmaz. Sayaç, LLM yanıtı
    beklenirken satır kilitli kalmasın diye hemen kaydedilir.
    """
    settings = get_settings()
    now = now or utc_now()
    if settings.daily_chat_minutes <= 0:
        return _status(settings, 0, 0, None)

    # Satır kilitlenir: aynı anda gelen iki mesaj (ör. iki sekme) aynı hakkı iki kez kullanamasın.
    db.execute(
        insert(DailyUsage)
        .values(user_id=user_id, window_start=now, last_message_at=now)
        .on_conflict_do_nothing()
    )
    usage = db.scalars(
        select(DailyUsage)
        .where(DailyUsage.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if _expired(usage, now):
        usage.window_start = usage.last_message_at = now
        usage.active_seconds = usage.messages = 0

    active = usage.active_seconds + _gap_seconds(usage, now, settings)
    status = _status(settings, active, usage.messages, usage.window_start + WINDOW)
    if not status.limited:
        usage.active_seconds = active
        usage.messages += 1
        usage.last_message_at = now
    db.commit()
    return status
