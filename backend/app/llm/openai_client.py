"""OpenAI (ChatGPT) API istemcisi: Responses API, resmî `openai` SDK'sı."""

import threading
import time
from typing import Any

import openai
from pydantic import BaseModel, ValidationError

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult
from app.llm.text_utils import trim_to_last_sentence


def strict_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """Pydantic şemasını OpenAI'ın "strict" biçimine çevirir.

    Strict biçimde her alan zorunludur ve fazladan alan yasaktır. Varsayılan değer ve metin
    uzunluğu kuralları şemadan çıkarılır; uzunluk sınırı modele açıklama olarak yazılır. Asıl
    denetimi yine Pydantic yapar.
    """
    return _strict(schema.model_json_schema())


def _strict(node: Any) -> Any:
    if isinstance(node, list):
        return [_strict(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"]}  # $ref yanında başka anahtar bulunamaz
    result: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("default", "title", "maxLength"):
            continue
        if key in ("properties", "$defs"):
            # Buradaki anahtarlar alan adıdır; "title" adlı bir alan silinmemeli.
            result[key] = {name: _strict(child) for name, child in value.items()}
        else:
            result[key] = _strict(value)
    if "maxLength" in node:
        limit = f"En fazla {node['maxLength']} karakter."
        result["description"] = f"{result.get('description', '')} {limit}".strip()
    if node.get("type") == "object":
        result["required"] = list(node.get("properties", {}))
        result["additionalProperties"] = False
    return result


class OpenAIClient(LLMClient):
    provider = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = 0.7,
        max_output_tokens: int = 4096,
        timeout_seconds: float = 30,
        reasoning_effort: str | None = "low",
    ) -> None:
        self.model = model
        self._has_key = bool(api_key)
        self._temperature = temperature
        # Modelin "düşünme" tokenları da bu sınıra dahildir.
        self._max_output_tokens = max_output_tokens
        self._effort = reasoning_effort.lower() if reasoning_effort else None
        # Süreç boyunca harcanan token (maliyet raporu için; scripts/eval_dialogue.py).
        self.usage = {"input": 0, "cached": 0, "output": 0}
        self._usage_lock = threading.Lock()
        self._client = openai.OpenAI(
            api_key=api_key or "anahtar-yok",
            timeout=timeout_seconds,
            max_retries=1,  # geçici hatalar bir kez daha denenir
        )

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        text, latency_ms, truncated = self._call(system, messages, self._temperature)
        if truncated:
            # Yarım cümle kullanıcıya gitmez: son tam cümleye kadar kısaltılır.
            text = trim_to_last_sentence(text)
            if not text:
                raise LLMError("OpenAI yanıtı token sınırında kesildi (tam cümle yok).")
        return LLMResult(text=text, model=self.model, latency_ms=latency_ms)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        output_format = {
            "type": "json_schema",
            "name": schema.__name__,
            "strict": True,
            "schema": strict_schema(schema),
        }
        text, _, truncated = self._call(system, messages, 0, text={"format": output_format})
        if truncated:
            raise LLMError("OpenAI yanıtı token sınırında kesildi (JSON yarım).")
        try:
            return schema.model_validate_json(text)
        except ValidationError as exc:
            raise LLMError("LLM şemaya uymayan bir yanıt döndürdü.") from exc

    def _count(self, usage: Any) -> None:
        if usage is None:
            return
        details = getattr(usage, "input_tokens_details", None)
        with self._usage_lock:
            self.usage["input"] += usage.input_tokens
            self.usage["cached"] += getattr(details, "cached_tokens", 0) or 0
            self.usage["output"] += usage.output_tokens

    def _call(
        self, system: str, messages: list[LLMMessage], temperature: float, **extra: Any
    ) -> tuple[str, int, bool]:
        if not self._has_key:
            # Uygulama yine açılır; sohbet, kullanıcıya yedek metin gösterir.
            raise LLMError("LLM_API_KEY ayarlanmamış.")
        params: dict[str, Any] = {
            "model": self.model,
            "instructions": system,
            "input": [{"role": m.role, "content": m.content} for m in messages],
            "max_output_tokens": self._max_output_tokens,
            # Yanıt OpenAI'da "uygulama durumu" olarak saklanmaz (veri minimizasyonu).
            "store": False,
            **extra,
        }
        if self._effort:
            params["reasoning"] = {"effort": self._effort}
        if self._effort == "none":
            # Düşünme açıkken sıcaklık ayarı HTTP 400 verebilir; yalnızca kapalıyken gönderilir.
            params["temperature"] = temperature
        started = time.perf_counter()
        try:
            response = self._client.responses.create(**params)
        except openai.APIStatusError as exc:
            raise LLMError(f"OpenAI API hatası (HTTP {exc.status_code}): {_reason(exc)}") from exc
        except Exception as exc:  # ağ ve zaman aşımı hataları
            raise LLMError(f"OpenAI'a ulaşılamadı ({type(exc).__name__}).") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        self._count(response.usage)
        truncated = False
        if response.status == "incomplete":
            reason = response.incomplete_details.reason if response.incomplete_details else None
            if reason != "max_output_tokens":
                raise LLMError(f"OpenAI yanıtı tamamlanmadı ({reason}).")
            truncated = True
        elif response.status != "completed":
            raise LLMError(f"OpenAI yanıtı tamamlanmadı ({response.status}).")
        text = response.output_text.strip()
        if not text:
            # Modelin yanıtı reddetmesi (refusal) de buraya düşer.
            raise LLMError("OpenAI boş yanıt döndürdü ya da yanıt vermeyi reddetti.")
        return text, latency_ms, truncated


def _reason(exc: openai.APIStatusError) -> str:
    """Teşhis için kısa neden. Sunucunun serbest metni aktarılmaz: anahtarın bir kısmını
    ya da gönderilen içeriği barındırabilir."""
    if exc.status_code == 401:
        return "API anahtarı geçersiz."
    if exc.code in ("insufficient_quota", "billing_hard_limit_reached"):
        return "kredi bitmiş ya da harcama sınırına ulaşılmış."
    if exc.status_code == 404:
        return "model bulunamadı; LLM_MODEL değerini kontrol edin."
    parts = [str(p) for p in (exc.code, exc.param) if p]
    return ", ".join(parts) or type(exc).__name__
