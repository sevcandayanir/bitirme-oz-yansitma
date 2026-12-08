"""Uygulama ayarları.

Tüm ayarlar ortam değişkenlerinden (veya .env dosyasından) okunur.
Gizli bilgiler (API anahtarları, parolalar) koda asla yazılmaz.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Öz-Yansıtma ve Rehberlik Sistemi"
    environment: str = "development"
    database_url: str = "postgresql://app:app@localhost:5432/app"
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    """Ayarları bir kez oluşturur ve sonraki çağrılarda aynı nesneyi döndürür."""
    return Settings()
