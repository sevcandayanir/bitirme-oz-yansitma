"""İstem (prompt) dosyalarını okur. İstemler kodda değil, düzenlenebilir .md dosyalarındadır."""

from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "prompts"


@lru_cache
def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
