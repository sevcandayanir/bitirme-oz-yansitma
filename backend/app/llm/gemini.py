"""Google Gemini API istemcisi (google-genai SDK)."""

import threading
import time

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult
from app.llm.text_utils import trim_to_last_sentence

# Geçici hatalar bir kez daha denenir. 504: Gemini sunucusu yoğunlukta süreyi doldurdu.
RETRYABLE_STATUS_CODES = [429, 500, 502, 503, 504]


class GeminiClient(LLMClient):
    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = 0.7,
        max_output_tokens: int = 2048,
        timeout_seconds: float = 30,
        thinking_level: str | None = "low",
    ) -> None:
        self.model = model
        self._has_key = bool(api_key)
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        # Gemini 3 modelleri yanıt vermeden önce "düşünür". Sohbet için düşük seviye yeterli ve
        # yanıt süresini belirgin biçimde kısaltır. Desteklemeyen modeller için boş bırakılır.
        self._thinking = (
            types.ThinkingConfig(thinking_level=thinking_level.upper()) if thinking_level else None
        )
        # Süreç boyunca harcanan token (ölçüm betikleri; scripts/olcum.py).
        self.usage = {"input": 0, "cached": 0, "output": 0}
        self._usage_lock = threading.Lock()
        self._client = genai.Client(
            api_key=api_key or "anahtar-yok",
            http_options=types.HttpOptions(
                timeout=int(timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=2, http_status_codes=RETRYABLE_STATUS_CODES
                ),
            ),
        )

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=self._temperature,
            max_output_tokens=self._max_output_tokens,
            thinking_config=self._thinking,
        )
        text, latency_ms, finish_reason = self._call(messages, config)
        if "MAX_TOKENS" in finish_reason:
            # Yarım cümle kullanıcıya gitmez: son tam cümleye kadar kısaltılır.
            text = trim_to_last_sentence(text)
            if not text:
                raise LLMError("Gemini yanıtı token sınırında kesildi (tam cümle yok).")
        return LLMResult(text=text, model=self.model, latency_ms=latency_ms)

    def generate_structured[T: BaseModel](
        self, system: str, messages: list[LLMMessage], schema: type[T]
    ) -> T:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0,
            max_output_tokens=self._max_output_tokens,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            thinking_config=self._thinking,
        )
        text, _, _ = self._call(messages, config)
        try:
            return schema.model_validate_json(text)
        except ValidationError as exc:
            raise LLMError("LLM şemaya uymayan bir yanıt döndürdü.") from exc

    def _count(self, usage: types.GenerateContentResponseUsageMetadata | None) -> None:
        if usage is None:
            return
        with self._usage_lock:
            self.usage["input"] += usage.prompt_token_count or 0
            self.usage["cached"] += usage.cached_content_token_count or 0
            # "Düşünme" tokenları da çıktı olarak ücretlendirilir.
            self.usage["output"] += (usage.candidates_token_count or 0) + (
                usage.thoughts_token_count or 0
            )

    def _call(
        self, messages: list[LLMMessage], config: types.GenerateContentConfig
    ) -> tuple[str, int, str]:
        if not self._has_key:
            # Uygulama yine açılır; sohbet, kullanıcıya yedek metin gösterir.
            raise LLMError("LLM_API_KEY ayarlanmamış.")
        contents = [
            types.Content(
                role="model" if m.role == "assistant" else "user",
                parts=[types.Part.from_text(text=m.content)],
            )
            for m in messages
        ]
        started = time.perf_counter()
        try:
            response = self._client.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except errors.APIError as exc:
            # Google'ın hata açıklaması kullanıcı metnini içermez; teşhis için aktarılır.
            detail = (exc.message or exc.status or "").strip()[:200]
            raise LLMError(f"Gemini API hatası (HTTP {exc.code}): {detail}") from exc
        except Exception as exc:  # ağ ve zaman aşımı hataları
            raise LLMError(f"Gemini'ye ulaşılamadı ({type(exc).__name__}).") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        self._count(getattr(response, "usage_metadata", None))
        if not response.text:
            reason = response.candidates[0].finish_reason if response.candidates else None
            raise LLMError(f"Gemini boş yanıt döndürdü (finish_reason={reason}).")
        reason = response.candidates[0].finish_reason if response.candidates else None
        return response.text.strip(), latency_ms, str(reason or "")
