"""Etik kategoriye göre yanıt talimatına eklenecek zorunlu öğeler."""

from functools import lru_cache
from pathlib import Path

import yaml

POLICY_FILE = Path(__file__).parent / "policies_tr.yaml"


@lru_cache
def policies() -> dict[str, list[str]]:
    return yaml.safe_load(POLICY_FILE.read_text(encoding="utf-8"))


def policy_instructions(category: str | None, chat: bool = False) -> str | None:
    """chat: gündelik sohbet. Sınır her mesajda baştan anlatılmaz ve mesajın geri kalanını kapatmaz
    (Sevcan, 2026-12-30: gereksiz "romantik ilişki kuramam" cümleleri)."""
    rules = policies().get(category or "")
    if not rules:
        return None
    lines = "\n".join(f"- {rule}" for rule in rules)
    rule = (
        "Sınırı bir cümleyle söyle, bu sohbette zaten söylediysen tekrarlama; asıl söylediğine"
        " karşılık ver:"
        if chat
        else "Bu yanıtta mutlaka:"
    )
    return f"## Bu mesaj için etik sınır talimatı\n\n{rule}\n{lines}"
