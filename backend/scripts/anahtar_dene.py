"""Anahtarları kısa bir mesajla dener; ölçüm başlamadan sorun görünsün.

python -m scripts.anahtar_dene openai gemini
"""

import sys

from app.llm.base import LLMError, LLMMessage
from scripts.olcum import client_for


def main() -> int:
    for provider in sys.argv[1:]:
        llm = client_for(provider)
        try:
            result = llm.generate("Tek sözcükle yanıt ver.", [LLMMessage("user", "Merhaba")])
        except LLMError as exc:
            print(f"{provider} çalışmadı: {exc}")
            return 1
        print(f"{provider} çalışıyor: {llm.model}, {result.latency_ms / 1000:.1f} sn")
    return 0


if __name__ == "__main__":
    sys.exit(main())
