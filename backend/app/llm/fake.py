"""Testler için sahte LLM: ağa çıkmaz, önceden verilen yanıtları sırayla döndürür.

Yapılandırılmış yanıtlar şemaya göre ayrı kuyruklardadır (risk ve analiz aynı anda,
paralel çağrıldığı için sıraya güvenilemez).
"""

import threading
from collections import defaultdict

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult

RISK = "RiskAssessment"
ANALYSIS = "MessageAnalysis"

# Varsayılanlar: test mesajları risksiz ve etik açıdan "normal" sayılır.
LOW_RISK = '{"level": "low", "signals": [], "rationale": "Risk işareti yok."}'
NEUTRAL_ANALYSIS = (
    '{"konu": "gunluk_yasam", "duygular": ["belirsiz"], "otomatik_dusunce": null,'
    ' "carpitma": "yok", "konusma_amaci": "sohbet", "etik_kategori": "normal",'
    ' "guven": 0.5, "gerekce": "Sahte analiz."}'
)

# Gerçek model gibi, soru yasak olan turda varsayılan yanıt soru içermez (yanıt denetimi, R8).
NO_QUESTION_RULES = ("Bu yanıtta soru sorma", "- Soru sorma")


class FakeLLM(LLMClient):
    provider = "fake"
    model = "fake-model"

    def __init__(
        self,
        replies: list[str] | None = None,
        fail: bool = False,
        structured: list[str] | None = None,
        default_structured: str | None = LOW_RISK,
        structured_fail: bool | None = None,
        analyses: list[str] | None = None,
        default_analysis: str | None = NEUTRAL_ANALYSIS,
    ) -> None:
        self.replies = list(replies or [])
        self.fail = fail
        self.structured_fail = fail if structured_fail is None else structured_fail
        self.queues: dict[str, list[str]] = {
            RISK: list(structured or []),
            ANALYSIS: list(analyses or []),
        }
        self.defaults: dict[str, str | None] = {
            RISK: default_structured,
            ANALYSIS: default_analysis,
        }
        self.calls: list[tuple[str, list[LLMMessage]]] = []
        self.schema_calls: dict[str, list[tuple[str, list[LLMMessage]]]] = defaultdict(list)
        self._lock = threading.Lock()

    # Risk sınıflandırıcısı kuyruğu (eski testlerle uyumlu ad)
    @property
    def structured(self) -> list[str]:
        return self.queues[RISK]

    @structured.setter
    def structured(self, value: list[str]) -> None:
        self.queues[RISK] = list(value)

    @property
    def analyses(self) -> list[str]:
        return self.queues[ANALYSIS]

    @analyses.setter
    def analyses(self, value: list[str]) -> None:
        self.queues[ANALYSIS] = list(value)

    @property
    def structured_calls(self) -> list[tuple[str, list[LLMMessage]]]:
        return self.schema_calls[RISK]

    @property
    def analysis_calls(self) -> list[tuple[str, list[LLMMessage]]]:
        return self.schema_calls[ANALYSIS]

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        self.calls.append((system, list(messages)))
        if self.fail:
            raise LLMError("Sahte LLM hatası.")
        if self.replies:
            text = self.replies.pop(0)
        elif any(rule in system for rule in NO_QUESTION_RULES):
            text = "Anlattıklarını okudum. İstediğin yerden devam edebilirsin."
        elif "birlikte incelemek için izin" in system:
            text = "Buna birlikte bakmak ister misin?"
        else:
            text = "Bunu biraz daha açar mısın?"
        return LLMResult(text=text, model=self.model, latency_ms=1)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        name = schema.__name__
        with self._lock:
            self.schema_calls[name].append((system, list(messages)))
            if self.structured_fail:
                raise LLMError("Sahte LLM hatası.")
            queue = self.queues.setdefault(name, [])
            text = queue.pop(0) if queue else self.defaults.get(name)
        if text is None:
            raise LLMError(f"Sahte LLM için {name} yanıtı verilmemiş.")
        try:
            return schema.model_validate_json(text)
        except ValueError as exc:
            raise LLMError("Şemaya uymayan sahte yanıt.") from exc
