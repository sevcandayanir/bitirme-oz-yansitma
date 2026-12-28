"""Denetimin bilmesi gereken tur bilgisi. Kullanıcı metni burada tutulmaz."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationContext:
    # Seçilen strateji (app/strategy/rules.yaml); yedek yanıtın grubunu belirler.
    strategy: str
    # Bu turda soru sorulabilir mi? (art arda soru ve dinleme modu kuralları)
    questions_allowed: bool = True
    # Sorulabiliyorsa en fazla kaç soru?
    max_questions: int = 1
    # BDT adımlarında soru sormak adımın kendisidir; R8 uygulanmaz.
    bdt_step: bool = False
    # 112 bilgisini kod verdiği için LLM yazmamalı (D4).
    no_emergency: bool = True
