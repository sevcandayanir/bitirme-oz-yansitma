"""Uygulama ayarları.

Tüm ayarlar ortam değişkenlerinden (veya .env dosyasından) okunur.
Gizli bilgiler (API anahtarları, parolalar) koda asla yazılmaz.
"""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "gelistirme-icin-guvensiz-anahtar-degistirin"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "BetweenUs: Öz-Yansıtma ve Rehberlik Sistemi"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://app:app@localhost:5432/app"
    cors_origins: list[str] = ["http://localhost:5173"]

    # Giriş belirteci (JWT) ayarları
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    # Kayıt sırasında kabul edilmesi gereken metinlerin sürümü.
    # Metin değişirse sürüm artırılır; eski kabuller kayıtta kalır.
    consent_version: str = "2026-12-v1"

    # LLM ayarları. Sağlayıcı değiştirmek için yalnızca bunlar değişir.
    llm_provider: str = "fake"  # "gemini", "openai" veya testler için "fake"
    llm_api_key: str = ""
    llm_model: str = "gemini-3.1-flash-lite"
    # Yalnızca kullanıcıya giden yanıt için başka bir model (aynı sağlayıcı ve anahtar). Boşsa
    # llm_model kullanılır; risk ve analiz her zaman llm_model ile yapılır.
    llm_reply_model: str = ""
    llm_temperature: float = 0.7
    llm_timeout_seconds: float = 30
    # "Düşünme" seviyesi. Gemini 3: minimal, low, medium, high. OpenAI: none, low, medium, high.
    # Desteklemeyen modelde boş bırakın.
    llm_thinking_level: str = "low"
    # Embedding (bilgi tabanı araması). "local": Hugging Face modeli bilgisayarda çalışır;
    # "fake": testler için, model indirmeden çalışan basit sahte embedding.
    embedding_provider: str = "local"
    embedding_model: str = "BAAI/bge-m3"
    # Vektör boyutu veritabanı şemasında sabittir; model değişirse migration gerekir.
    embedding_dim: int = 1024
    knowledge_base_dir: str = "knowledge_base"
    # Strateji odaklı RAG (Aşama 6): seçilen stratejinin etiketiyle en fazla `rag_top_k` parça
    # getirilir; benzerliği `rag_min_score` altındaki parçalar kullanılmaz.
    rag_enabled: bool = True
    rag_top_k: int = 2
    rag_min_score: float = 0.3

    # LLM'e bağlam olarak gönderilecek en fazla geçmiş mesaj sayısı (veri minimizasyonu)
    chat_history_limit: int = 30
    # Risk sınıflandırıcısına bağlam olarak verilen önceki kullanıcı mesajı sayısı.
    risk_context_messages: int = 3
    # Kullanılmıyor (Adım 2'den beri kriz sonrası takip konuşmanın güvenlik durumuyla yapılır);
    # eski .env dosyaları bozulmasın diye duruyor.
    risk_followup_messages: int = 3
    # İzleme durumunda art arda bu kadar işaretsiz mesajdan sonra normale dönülür (Sevcan'ın
    # kararı, 2026-12-10: başlangıç için 5).
    safety_quiet_limit: int = 5
    # Kullanılmıyor (2026-12-18'den beri 112 konuşmada bir kez verilir); eski .env dosyaları
    # bozulmasın diye duruyor.
    support_reminder_every: int = 3
    # Kriz uyarılarını azaltma (Sevcan, 2026-12-18): kendine zarar sorusu yalnızca kullanıcı kendine
    # zarar / intihar ile ilgili bir şey söylediğinde sorulur. True yapılırsa eski davranış geri
    # gelir: art arda iki orta seviyede (ör. umutsuzluk) de nazik soru sorulur. Danışmanın görüşüne
    # göre değiştirilebilsin diye ayar olarak duruyor.
    safety_question_on_distress: bool = False
    # Konuşma notu ve ona bağlı kurallar (app/strategy/note.py). False: 2026-12-24 öncesi davranış;
    # önce/sonra karşılaştırması için (scripts/eval_dialogue.py).
    conversation_note_enabled: bool = True
    # İlk cümlede kullanıcının sözünü geri okuyan yanıt düzeltilir (R12, validator/echo.py).
    echo_guard_enabled: bool = True
    # Yanıt talimatı. "klasik": system_tr.md + strateji şablonları; "sade": system_sade_tr.md +
    # strateji başına tek amaç (app/strategy/goals_tr.yaml). Güvenlik talimatları ikisinde de aynı.
    reply_style: Literal["klasik", "sade"] = "klasik"
    # Günlük sohbet sınırı (Sevcan'ın kararı, 2026-12-23; app/usage). Aşırı kullanımı sınırlamak
    # için kullanıcı başına 24 saatte `daily_chat_minutes` dakika aktif sohbet. 0: sınır kapalı
    # (ör. uzun denemeler). Danışmanın görüşüne göre değiştirilebilsin diye ayar olarak duruyor.
    daily_chat_minutes: int = 60
    daily_break_minutes: int = 30  # bu kadar sohbetten sonra arayüz mola önerir
    daily_warning_minutes: int = 10  # son bu kadar dakikada uyarı çıkar, konuşma toparlanır
    daily_idle_minutes: int = 3  # iki mesaj arasında en fazla bu kadarı süreden sayılır
    daily_message_limit: int = 60  # maliyet için mesaj üst sınırı (aynı 24 saatte)
    # Demo/uzman testi modu: arayüz her yanıtın altında sistemin karar izini gösterir.
    # Son kullanıcıya kapalıdır; üretimde açılamaz.
    demo_mode: bool = False

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, value: str) -> str:
        """`postgresql://` adreslerini psycopg 3 sürücüsüyle kullanır."""
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    def validate_for_production(self) -> None:
        """Üretim ortamında geliştirme anahtarıyla çalışmayı engeller."""
        if self.environment == "production" and self.jwt_secret == DEV_JWT_SECRET:
            raise RuntimeError("Üretim ortamında JWT_SECRET ayarlanmalıdır.")
        if self.environment == "production" and self.demo_mode:
            raise RuntimeError("Üretim ortamında DEMO_MODE açılamaz.")


@lru_cache
def get_settings() -> Settings:
    """Ayarları bir kez oluşturur ve sonraki çağrılarda aynı nesneyi döndürür."""
    return Settings()
