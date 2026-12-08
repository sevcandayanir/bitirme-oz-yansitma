"""Testler için sahte LLM: ağa çıkmaz, önceden verilen yanıtları sırayla döndürür."""

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult


class FakeLLM(LLMClient):
    provider = "fake"
    model = "fake-model"

    def __init__(self, replies: list[str] | None = None, fail: bool = False) -> None:
        self.replies = list(replies or [])
        self.fail = fail
        self.calls: list[tuple[str, list[LLMMessage]]] = []

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        self.calls.append((system, list(messages)))
        if self.fail:
            raise LLMError("Sahte LLM hatası.")
        text = self.replies.pop(0) if self.replies else "Bunu biraz daha açar mısın?"
        return LLMResult(text=text, model=self.model, latency_ms=1)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        result = self.generate(system, messages)
        try:
            return schema.model_validate_json(result.text)
        except ValueError as exc:
            raise LLMError("Şemaya uymayan sahte yanıt.") from exc
