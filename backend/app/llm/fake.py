"""Testler için sahte LLM: ağa çıkmaz, önceden verilen yanıtları sırayla döndürür."""

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult

# Risk sınıflandırıcısı için varsayılan yanıt: test mesajları risksiz sayılır.
LOW_RISK = '{"level": "low", "signals": [], "rationale": "Risk işareti yok."}'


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
    ) -> None:
        self.replies = list(replies or [])
        self.fail = fail
        self.structured = list(structured or [])
        self.default_structured = default_structured
        self.structured_fail = fail if structured_fail is None else structured_fail
        self.calls: list[tuple[str, list[LLMMessage]]] = []
        self.structured_calls: list[tuple[str, list[LLMMessage]]] = []

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        self.calls.append((system, list(messages)))
        if self.fail:
            raise LLMError("Sahte LLM hatası.")
        text = self.replies.pop(0) if self.replies else "Bunu biraz daha açar mısın?"
        return LLMResult(text=text, model=self.model, latency_ms=1)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        self.structured_calls.append((system, list(messages)))
        if self.structured_fail:
            raise LLMError("Sahte LLM hatası.")
        text = self.structured.pop(0) if self.structured else self.default_structured
        if text is None:
            raise LLMError("Sahte LLM için yapılandırılmış yanıt verilmemiş.")
        try:
            return schema.model_validate_json(text)
        except ValueError as exc:
            raise LLMError("Şemaya uymayan sahte yanıt.") from exc
