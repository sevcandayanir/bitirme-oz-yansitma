"""Güvenlik metni testlerinin ortak yardımcısı."""

from app.safety.risk import lexicon


def after_ack(content: str, key: str = "assessment_ack") -> str:
    """Geçiş cümlesinden sonrası; cümle onaylı söylenişlerden biri olmalı."""
    found = [a for a in lexicon.responses()[key] if content.startswith(f"{a} ")]
    assert len(found) == 1, content
    return content.removeprefix(f"{found[0]} ")
