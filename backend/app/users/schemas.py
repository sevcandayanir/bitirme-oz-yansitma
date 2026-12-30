"""Kullanıcı API'sinin girdi ve çıktı şemaları."""

import re
import uuid
from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

NICKNAME_PATTERN = re.compile(r"^[A-Za-z0-9ÇĞİÖŞÜçğıöşü_.-]{3,30}$")

AgeRange = Literal["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
# Tanışma ekranındaki seçmeli sorular
PreferredStyle = Literal["soru", "karisik"]
TrustedPerson = Literal["evet", "hayir", "emin_degilim"]
# Aydınlatma ile açık rıza ayrı metinlerdir; yurt dışına aktarımın rızası da ayrı alınır
# (danışman onayı, 2026-12-28, karar 5.2). Metinler: frontend/src/api/auth.ts
ConsentType = Literal[
    "bilgilendirme", "aydinlatma", "veri_isleme", "yurtdisi_aktarim", "yas_beyani"
]

# Kısa tanışma testinin şıkları. Soru metinleri: docs/tanisma_testi.md
HardDay = Literal["yalniz", "konusmak", "oyalanmak", "hareket"]
Stuck = Literal["dusunmek", "cozmek", "ara_vermek", "danismak"]
Deciding = Literal["mantik", "ic_ses", "yakinlar", "zaman"]
Sharing = Literal["kolay", "konuya_gore", "zor", "yazarak"]
Explaining = Literal["kisa", "ornekli", "ayrintili"]

# Kayıt için kabul edilmesi zorunlu metinler.
REQUIRED_CONSENTS: tuple[ConsentType, ...] = get_args(ConsentType)


class RegisterRequest(BaseModel):
    nickname: str = Field(examples=["mavi_kus"])
    password: str = Field(min_length=8, max_length=128)
    accepted_consents: list[ConsentType] = Field(
        description="Kullanıcının kabul ettiği metinler. Hepsi zorunludur.",
        examples=[list(REQUIRED_CONSENTS)],
    )

    @field_validator("nickname")
    @classmethod
    def check_nickname(cls, value: str) -> str:
        value = value.strip()
        if not NICKNAME_PATTERN.fullmatch(value):
            raise ValueError(
                "Takma ad 3-30 karakter olmalı; harf, rakam, nokta, tire ve alt çizgi içerebilir."
            )
        return value

    @field_validator("accepted_consents")
    @classmethod
    def check_required_consents(cls, value: list[ConsentType]) -> list[ConsentType]:
        missing = [c for c in REQUIRED_CONSENTS if c not in value]
        if missing:
            raise ValueError(f"Kayıt için şu metinlerin kabulü gerekir: {', '.join(missing)}")
        return list(dict.fromkeys(value))


class PrivacyInfo(BaseModel):
    """Aydınlatma metninin kuruluma göre değişen kısmı. Boş alan: henüz belirlenmedi."""

    provider: Literal["gemini", "openai", "fake"]
    controller: str
    contact: str


class LoginRequest(BaseModel):
    nickname: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    nickname: str
    created_at: datetime


class ProfileData(BaseModel):
    """Profil alanlarının hepsi isteğe bağlıdır. Boş bırakılan alan saklanmaz."""

    model_config = ConfigDict(from_attributes=True)

    age_range: AgeRange | None = None
    marital_status: str | None = Field(default=None, max_length=50)
    education_occupation: str | None = Field(default=None, max_length=200)
    test_hard_day: HardDay | None = None
    test_stuck: Stuck | None = None
    test_deciding: Deciding | None = None
    test_sharing: Sharing | None = None
    test_explaining: Explaining | None = None
    life_conditions: str | None = Field(default=None, max_length=2000)
    important_events: str | None = Field(default=None, max_length=2000)
    stated_concerns: str | None = Field(default=None, max_length=2000)
    goals: str | None = Field(default=None, max_length=2000)
    preferred_style: PreferredStyle | None = None
    has_trusted_person: TrustedPerson | None = None

    @field_validator("preferred_style", mode="before")
    @classmethod
    def drop_removed_choice(cls, value: str | None) -> str | None:
        # Formdan kaldırılan seçenek (2026-12-30) eski profillerde kayıtlı olabilir.
        return None if value == "dinleme" else value

    @field_validator(
        "marital_status",
        "education_occupation",
        "life_conditions",
        "important_events",
        "stated_concerns",
        "goals",
    )
    @classmethod
    def blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ProfileSection(BaseModel):
    """Okunur profilin bir bölümü. Anahtarlar arayüzdeki soru adımlarıyla aynıdır."""

    key: Literal["gelis", "simdi", "temel", "gunluk", "konusma"]
    lines: list[str]


class MemoryData(BaseModel):
    """Sohbetler arası onaylı kısa özet (PR B). Onay kapalıyken özet tutulmaz."""

    model_config = ConfigDict(from_attributes=True)

    memory_opt_in: bool = False
    memory_summary: str | None = Field(default=None, max_length=800)

    @field_validator("memory_summary")
    @classmethod
    def blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ConsentRequest(BaseModel):
    consent_type: ConsentType


class ConsentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    consent_type: str
    version: str
    accepted_at: datetime
