"""Etik kategoriye göre yanıt talimatına eklenecek zorunlu öğeler."""

from functools import lru_cache
from pathlib import Path

import yaml

POLICY_FILE = Path(__file__).parent / "policies_tr.yaml"


@lru_cache
def policies() -> dict[str, list[str]]:
    return yaml.safe_load(POLICY_FILE.read_text(encoding="utf-8"))


def policy_instructions(category: str | None) -> str | None:
    rules = policies().get(category or "")
    if not rules:
        return None
    lines = "\n".join(f"- {rule}" for rule in rules)
    return f"## Bu mesaj için etik sınır talimatı\n\nBu yanıtta mutlaka:\n{lines}"
