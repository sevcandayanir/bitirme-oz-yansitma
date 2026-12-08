"""LLM bağlantısını teşhis eder: aynı kısa mesajı birkaç kez gönderip süreyi veya hatayı yazar.

Kullanım (proje klasöründe):
    docker compose exec backend python -m scripts.llm_check
"""

import time

from app.core.config import get_settings
from app.llm.base import LLMError, LLMMessage
from app.llm.factory import get_llm_client

MESSAGE = "Bugün iş yerinde bir arkadaşımla tartıştık, çok sinirliyim."


def main(tries: int = 3) -> None:
    settings = get_settings()
    print(f"Sağlayıcı: {settings.llm_provider}, model: {settings.llm_model}")
    print(f"Anahtar: {'var' if settings.llm_api_key else 'YOK'}")
    print(f"Düşünme seviyesi: {settings.llm_thinking_level or '-'}")
    print(f"Zaman aşımı: {settings.llm_timeout_seconds} sn\n")
    client = get_llm_client()
    for i in range(1, tries + 1):
        started = time.perf_counter()
        try:
            result = client.generate("Kısa yanıt ver.", [LLMMessage("user", MESSAGE)])
            print(f"{i}. deneme: başarılı, {result.latency_ms} ms -> {result.text[:60]!r}")
        except LLMError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            print(f"{i}. deneme: HATA, {elapsed} ms -> {exc}")


if __name__ == "__main__":
    main()
