"""Google Gemini API istemcisi (google-genai SDK)."""

import time

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult

# Geçici hatalarda (kota aşımı, sunucu hatası) SDK isteği kendisi yeniden dener.
RETRYABLE_STATUS_CODES = [429, 500, 502, 503, 504]


class GeminiClient(LLMClient):
    provider = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = 0.7,
        max_output_tokens: int = 1024,
        timeout_seconds: float = 30,
    ) -> None:
        self.model = model
        self._has_key = bool(api_key)
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._client = genai.Client(
            api_key=api_key or "anahtar-yok",
            http_options=types.HttpOptions(
                timeout=int(timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=3, http_status_codes=RETRYABLE_STATUS_CODES
                ),
            ),
        )

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=self._temperature,
            max_output_tokens=self._max_output_tokens,
        )
        text, latency_ms = self._call(messages, config)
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
        )
        text, _ = self._call(messages, config)
        try:
            return schema.model_validate_json(text)
        except ValidationError as exc:
            raise LLMError("LLM şemaya uymayan bir yanıt döndürdü.") from exc

    def _call(
        self, messages: list[LLMMessage], config: types.GenerateContentConfig
    ) -> tuple[str, int]:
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
            # Hata mesajında kullanıcı metni bulunmaz; yalnızca durum kodu aktarılır.
            raise LLMError(f"Gemini API hatası (HTTP {exc.code}).") from exc
        except Exception as exc:  # ağ ve zaman aşımı hataları
            raise LLMError(f"Gemini'ye ulaşılamadı ({type(exc).__name__}).") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if not response.text:
            raise LLMError("Gemini boş yanıt döndürdü.")
        return response.text.strip(), latency_ms
