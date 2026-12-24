"""Bu yanıtta soru sorulabilir mi, en fazla kaç tane? (Sevcan, 2026-12-24)

Eski kural tekti: önceki yanıt soruyla bittiyse bu yanıtta soru yok. Bu, seçilen stratejiden
habersiz olduğu için "tek bir soru sor" diyen stratejilerle çelişiyor, kısa cevap veren kullanıcıda
konuşmayı durduruyor ve açık kalan konunun önüne geçiyordu. Artık karar sırayla verilir; ilk tutan
geçerlidir ve nedeni karar izine yazılır.
"""

from dataclasses import dataclass

from app.strategy.note import Note

MAX_REQUESTED = 3  # kullanıcı daha çok soru istediğinde
MAX_IN_A_ROW = 3  # kullanıcı istemedikçe üst üste en fazla bu kadar yanıt soru içerir
SHORT_ANSWER_WORDS = 5
MAX_AFTER_SHORT_ANSWER = 2

# Şablonu soru sormayı gerektiren kurallar.
QUESTION_RULES = {
    "K12b_celiskili_duygu",
    "K14b_soylenen_ofke",
    "K15_olumsuz_davranis",
    "K15b_davranis_dogrulama",
    "K15c_acik_konu",
}


@dataclass(frozen=True)
class QuestionPolicy:
    limit: int
    reason: str

    def trace(self) -> dict:
        return {"limit": self.limit, "reason": self.reason}


def decide(
    note: Note,
    rule_id: str,
    text: str,
    *,
    listening: bool,
    must_ask: bool,
    previous_asked: bool,
) -> QuestionPolicy:
    """must_ask: güvenlik sorusu, öfke sorusu, BDT adımı, tahmin doğrulama ya da ret turu."""
    if listening:
        return QuestionPolicy(0, "dinleme modu")
    if must_ask:
        return QuestionPolicy(1, "bu adım bir soru gerektiriyor")
    if rule_id == "K4c_soru_istegi":
        return QuestionPolicy(MAX_REQUESTED, "kullanıcı daha çok soru istedi")
    if rule_id == "K5b_tavsiye_ihtiyac":
        return QuestionPolicy(1, "tavsiyeden önce ihtiyaç sorulur")
    if note.soru == "az":
        if previous_asked or rule_id == "K4b_itiraz":
            return QuestionPolicy(0, "kullanıcı daha az soru istedi")
        return QuestionPolicy(1, "soru serbest")
    if note.soru == "cok":
        return QuestionPolicy(MAX_REQUESTED, "kullanıcı daha çok soru istemişti")
    if not previous_asked:
        return QuestionPolicy(1, "soru serbest")
    if note.art_arda_soru >= MAX_IN_A_ROW:
        return QuestionPolicy(0, f"üst üste {note.art_arda_soru} yanıt soru içerdi")
    if note.acik_konu:
        return QuestionPolicy(1, "açık kalan konu var")
    if rule_id in QUESTION_RULES:
        return QuestionPolicy(1, "seçilen strateji bir soru gerektiriyor")
    if len(text.split()) <= SHORT_ANSWER_WORDS and note.art_arda_soru < MAX_AFTER_SHORT_ANSWER:
        return QuestionPolicy(1, "kısa cevap; konuşma durmasın")
    return QuestionPolicy(0, "önceki yanıt soruyla bitti")
