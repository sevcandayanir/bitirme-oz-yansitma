"""LLM sağlayıcılarının ortak kullandığı metin yardımcıları."""

import re

_SENTENCE_END = re.compile(r"[.!?…]+[\"”’')]*")


def trim_to_last_sentence(text: str) -> str:
    """Token sınırında kesilen yanıtın son tam cümlesine kadar olan kısmı."""
    ends = [m.end() for m in _SENTENCE_END.finditer(text)]
    return text[: ends[-1]].strip() if ends else ""
