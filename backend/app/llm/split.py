"""Yanıtı başka, analizleri asıl modelle üreten istemci (LLM_REPLY_MODEL)."""

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMMessage, LLMResult


class SplitLLM(LLMClient):
    """Risk ve mesaj analizi `main` ile, kullanıcıya giden yanıt `reply` ile yazılır. Böylece
    ölçülmüş risk katmanı değişmeden yalnızca yanıtın modeli değiştirilebilir."""

    def __init__(self, main: LLMClient, reply: LLMClient) -> None:
        self.main = main
        self.reply = reply
        self.provider = reply.provider
        self.model = reply.model

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        return self.reply.generate(system, messages)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        return self.main.generate_structured(system, messages, schema)
