"""Sağlayıcıdan bağımsız LLM arayüzü.

Uygulamanın geri kalanı yalnızca bu dosyadaki tipleri bilir. Gemini, başka bir bulut
sağlayıcısı veya testlerdeki sahte LLM aynı arayüzü uygular; sağlayıcı değiştirmek tek bir
ayardır (LLM_PROVIDER).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class LLMMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    latency_ms: int


class LLMError(Exception):
    """LLM'den yanıt alınamadı (ağ, kota, zaman aşımı, boş yanıt vb.)."""


class LLMClient(ABC):
    provider: str
    model: str

    @abstractmethod
    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        """Sistem talimatı ve konuşma geçmişine göre bir sonraki asistan mesajını üretir."""

    @abstractmethod
    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        """Yanıtı verilen Pydantic şemasına uyan JSON olarak üretir ve doğrular.

        Aşama 4'ten itibaren risk, etik ve analiz adımları bunu kullanacak.
        """
