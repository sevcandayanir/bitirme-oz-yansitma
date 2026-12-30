"""Kullanıcı, profil ve rıza tabloları.

Veri minimizasyonu: gerçek ad, e-posta veya telefon tutulmaz. Kimlik yalnızca takma addır.
Profil alanlarının hepsi isteğe bağlıdır; yaş tam değer yerine aralık olarak tutulur.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, utc_now


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    nickname: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    # passive_deletes: silme işini veritabanındaki ON DELETE CASCADE yapar.
    profile: Mapped["Profile | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    consents: Mapped[list["Consent"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    age_range: Mapped[str | None] = mapped_column(String(10))
    marital_status: Mapped[str | None] = mapped_column(String(50))
    education_occupation: Mapped[str | None] = mapped_column(String(200))
    life_conditions: Mapped[str | None] = mapped_column(Text)
    important_events: Mapped[str | None] = mapped_column(Text)
    # Olayın yazıldığı an: zamanla eskidiği için hem profilde hem modele tarihiyle verilir.
    important_events_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stated_concerns: Mapped[str | None] = mapped_column(Text)  # "Seni buraya ne getirdi?"
    goals: Mapped[str | None] = mapped_column(Text)  # "Buradan ne ummak istersin?"
    # Kısa tanışma testi: puanı ve sonucu yoktur, yalnızca seçilen şıklar tutulur.
    test_hard_day: Mapped[str | None] = mapped_column(String(20))
    test_stuck: Mapped[str | None] = mapped_column(String(20))
    test_deciding: Mapped[str | None] = mapped_column(String(20))
    test_sharing: Mapped[str | None] = mapped_column(String(20))
    test_explaining: Mapped[str | None] = mapped_column(String(20))
    preferred_style: Mapped[str | None] = mapped_column(String(20))
    has_trusted_person: Mapped[str | None] = mapped_column(String(20))
    # PR B (Sevcan'ın kararı, 2026-12-18): sohbetler arası kısa özet yalnızca açık onayla tutulur
    # (varsayılan kapalı). Kullanıcı özeti görür, düzeltir, siler; onayı kapatınca özet silinir.
    memory_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    memory_summary: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    user: Mapped[User] = relationship(back_populates="profile")


class Consent(Base):
    """Kullanıcının hangi metni, hangi sürümüyle, ne zaman kabul ettiğinin kaydı."""

    __tablename__ = "consents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    consent_type: Mapped[str] = mapped_column(String(50))
    version: Mapped[str] = mapped_column(String(30))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    user: Mapped[User] = relationship(back_populates="consents")
