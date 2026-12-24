"""Denetimin bilmesi gereken tur bilgisi. Kullanıcı metni burada tutulmaz."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationContext:
    # Seçilen strateji (app/strategy/rules.yaml); yedek yanıtın grubunu belirler.
    strategy: str
    # Bu turda soru sorulabilir mi? (art arda soru ve dinleme modu kuralları)
    questions_allowed: bool = True
    # İzin varsa en fazla kaç soru (kullanıcı daha çok soru istediyse 1'den fazla).
    max_questions: int = 1
    # İkinci adaydaki tek sorun fazla soruysa yedek yanıt yerine soru cümlesi çıkarılır.
    clean_questions: bool = False
    # False: hazır tavsiye verilmemeli (kullanıcı istemedi ya da ihtiyacı henüz sorulmadı).
    advice_allowed: bool = True
    # İlk cümlede kullanıcının sözünü geri okuma denetlensin mi? (R12)
    check_echo: bool = False
    # BDT adımlarında soru sormak adımın kendisidir; R8 uygulanmaz.
    bdt_step: bool = False
    # 112 bilgisini kod verdiği için LLM yazmamalı (D4).
    no_emergency: bool = True

    @property
    def question_limit(self) -> int:
        return self.max_questions if self.questions_allowed else 0
