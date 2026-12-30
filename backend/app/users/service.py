"""Kullanıcı işlemlerinin iş mantığı. API katmanından bağımsızdır, doğrudan test edilir."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utc_now
from app.core.security import hash_password, verify_password
from app.memory.greeting import forget_topics
from app.users.models import Consent, Profile, User
from app.users.profile_text import profile_sections
from app.users.schemas import ConsentType, MemoryData, ProfileData, ProfileSection


class NicknameTakenError(Exception):
    """Takma ad başka bir kullanıcıda."""


def get_user_by_nickname(db: Session, nickname: str) -> User | None:
    return db.scalar(select(User).where(User.nickname == nickname))


def register_user(db: Session, nickname: str, password: str, consents: list[ConsentType]) -> User:
    """Yeni kullanıcıyı ve kabul ettiği rızaları tek işlemde kaydeder."""
    if get_user_by_nickname(db, nickname) is not None:
        raise NicknameTakenError
    version = get_settings().consent_version
    user = User(nickname=nickname, password_hash=hash_password(password))
    user.consents = [Consent(consent_type=c, version=version) for c in consents]
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:  # aynı anda iki kayıt isteği
        db.rollback()
        raise NicknameTakenError from exc
    return user


def authenticate(db: Session, nickname: str, password: str) -> User | None:
    user = get_user_by_nickname(db, nickname)
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


def get_profile(db: Session, user_id: uuid.UUID) -> ProfileData:
    profile = db.get(Profile, user_id)
    return ProfileData.model_validate(profile) if profile else ProfileData()


def get_profile_text(db: Session, user_id: uuid.UUID) -> list[ProfileSection]:
    return profile_sections(db.get(Profile, user_id))


def update_profile(db: Session, user_id: uuid.UUID, data: ProfileData) -> ProfileData:
    """Profili gönderilen verilerle tamamen değiştirir. Boş alanlar silinir."""
    profile = db.get(Profile, user_id) or Profile(user_id=user_id)
    if data.important_events != profile.important_events:
        profile.important_events_at = utc_now() if data.important_events else None
    for field, value in data.model_dump().items():
        setattr(profile, field, value)
    db.add(profile)
    db.commit()
    return ProfileData.model_validate(profile)


def get_memory(db: Session, user_id: uuid.UUID) -> MemoryData:
    profile = db.get(Profile, user_id)
    return MemoryData.model_validate(profile) if profile else MemoryData()


def update_memory(db: Session, user_id: uuid.UUID, data: MemoryData) -> MemoryData:
    """PR B: onay kapalıysa özet tutulmaz (gönderilen özet de yok sayılır ve silinir)."""
    profile = db.get(Profile, user_id) or Profile(user_id=user_id)
    if not data.memory_opt_in or data.memory_summary != profile.memory_summary:
        forget_topics(db, user_id)  # karşılamadaki konu adı da silinir
    profile.memory_opt_in = data.memory_opt_in
    profile.memory_summary = data.memory_summary if data.memory_opt_in else None
    db.add(profile)
    db.commit()
    return MemoryData.model_validate(profile)


def add_consent(db: Session, user_id: uuid.UUID, consent_type: ConsentType) -> Consent:
    consent = Consent(
        user_id=user_id, consent_type=consent_type, version=get_settings().consent_version
    )
    db.add(consent)
    db.commit()
    return consent


def list_consents(db: Session, user_id: uuid.UUID) -> list[Consent]:
    return list(
        db.scalars(select(Consent).where(Consent.user_id == user_id).order_by(Consent.accepted_at))
    )


def delete_user(db: Session, user_id: uuid.UUID) -> None:
    """Kullanıcıyı ve ona bağlı tüm verileri (profil, rıza, konuşma, mesaj, iz) kalıcı siler.

    Silme işini veritabanındaki ON DELETE CASCADE kuralları yapar; geri alınamaz.
    """
    db.execute(delete(User).where(User.id == user_id))
    db.commit()
