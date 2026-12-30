"""Denetimin bilmesi gereken tur bilgisi. Kullanıcı metni burada tutulmaz."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationContext:
    # Seçilen strateji (app/strategy/rules.yaml); yedek yanıtın grubunu belirler.
    strategy: str
    # 112 bilgisini kod verdiği için LLM yazmamalı (D4).
    no_emergency: bool = True
