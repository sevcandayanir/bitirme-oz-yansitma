"""BDT esinli adımlar (Sevcan'ın kararı 2026-12-18; doğal geçişli hâli 2026-12-30).

Asistan terapist değildir, tanı koymaz, tedavi önermez. Bu modül konuşmanın hangi adımda olduğunu
tutar; geçişleri LLM değil KOD yapar. Adım ayrı bir bölüm gibi açılmaz: izin istenmez, adı
söylenmez, yalnızca botun bir sonraki merakıdır.

    anlama (olay) -> dusunce -> inceleme (başka açı) -> adim (küçük adım) -> anlama

Geçişi kullanıcının söylediği şey belirler (analizin `anlati` ve `otomatik_dusunce` alanları):

- anlama:   olay merak edilir; ilk mesajda hep burada kalınır. Olay anlaşılınca düşünce sorulur,
            kullanıcı düşüncesini zaten söylediyse doğrudan başka açıya geçilir.
- dusunce:  tek kez sorulur. Kullanıcı söylemezse olaya dönülür ve yeniden sorulmaz.
- inceleme: o düşünceye özel bir soru; en fazla `EXAMINE_TURNS` yanıt.
- adim:     kullanıcı düşüncesine kendisi başka bir yerden bakınca ne yapmak istediği sorulur.

Risk düşük değilse, kullanıcı yalnızca dinlenmek istiyorsa, duygu yoğunsa ya da kullanıcı
rahatladığını söylediyse olaya dönülür. Daha özel bir kural seçilirse adım o turda bekler.
"""

from dataclasses import dataclass

from app.analysis.analyzer import MessageAnalysis

RULE_ID = "K16_bdt"
EXAMINE_TURNS = 3
ASKED = -1_000_000  # bdt_turns: düşünce bu sohbette soruldu, bot kendiliğinden yeniden sormaz


@dataclass(frozen=True)
class Step:
    reason: str  # süreç panelinde görünür
    instruction: str
    rag: tuple[str, ...] = ()


STEPS = {
    "dusunce": Step(
        "Olay anlaşıldı; aklından ne geçtiği merak edilir.",
        "Olay anlaşıldı. Şimdi o an aklından ne geçtiğini ya da ne hissettiğini merak et;"
        " düşünceyi onun yerine sen yazma.",
    ),
    "inceleme": Step(
        "Kullanıcı düşüncesini söyledi; ona başka bir açıdan bakılır.",
        "Kullanıcı düşüncesini söyledi. Onu tartışma, savunmak zorunda bırakma ve anlattığını"
        " yeniden sorma; o düşünceye özel tek bir soruyla başka bir açıyı merak et.",
        ("sokratik_sorgulama", "bilissel_yeniden_degerlendirme"),
    ),
    "adim": Step(
        "Düşünceye başka bir açıdan bakıldı; ne yapmak istediği sorulur.",
        "Kullanıcı düşüncesine başka bir yerden baktı. Şimdi içinden ne yapmak geldiğini merak et;"
        " adımı sen önerme, ödev verme. Bir şey seçmezse bu da yeter.",
        ("davranissal_aktivasyon", "problem_cozme"),
    ),
}


@dataclass(frozen=True)
class PhaseChange:
    before: str
    after: str
    reason: str

    def trace(self) -> dict:
        return {"before": self.before, "after": self.after, "reason": self.reason}


def instruction(phase: str) -> str:
    return f"## Bu yanıt için merak ettiğin\n\n{STEPS[phase].instruction}"


def advance(
    conversation,
    risk_level: str,
    analysis: MessageAnalysis | None,
    listening_mode: bool,
) -> PhaseChange:
    """Bu mesajdan sonra yanıtın hangi adımla yazılacağını belirler. Adım, önceki yanıtta gerçekten
    kullanıldıysa (bdt_asked) kullanıcının cevabına göre ilerler."""
    # "onay": 2026-12-30'dan önceki sohbetlerde kalan izin adımı.
    before = "anlama" if conversation.bdt_phase == "onay" else conversation.bdt_phase
    asked = conversation.bdt_asked

    def go(phase: str, reason: str, turns: int = 0) -> PhaseChange:
        conversation.bdt_phase = phase
        conversation.bdt_turns = turns
        return PhaseChange(before, phase, reason)

    if risk_level != "low":
        return go("anlama", "risk düşük değil; adımlar durur")
    if listening_mode:
        return go("anlama", "kullanıcı yalnızca dinlenmek istiyor; olay konuşulur")
    if analysis is None:
        return PhaseChange(before, before, "analiz yok; adım bekliyor")
    if analysis.yogunluk == "yuksek":
        return go("anlama", "duygu yoğun; olayda kalınır")
    if "rahatlama" in analysis.duygular:
        return go("anlama", "kullanıcı rahatladığını söyledi", ASKED)

    if before == "anlama":
        turns = conversation.bdt_turns + 1
        first = turns == 1
        if analysis.otomatik_dusunce and not first:
            return go("inceleme", "kullanıcı düşüncesini kendisi söyledi")
        if turns >= 2 and analysis.anlati == "olay_anlasildi":
            return go("dusunce", "olay anlaşıldı")
        return go("anlama", "olay konuşuluyor", turns)

    if not asked:
        return PhaseChange(before, before, "önceki turda başka bir strateji seçildi; adım bekliyor")
    if analysis.anlati == "soruyu_gecti":
        return go("anlama", "kullanıcı soruyu geçti; olaya dönülür", ASKED)
    if before == "dusunce":
        if analysis.otomatik_dusunce:
            return go("inceleme", "kullanıcı düşüncesini söyledi")
        return go("anlama", "düşünce söylenmedi; olaya dönülür", ASKED)
    if before == "inceleme":
        turns = conversation.bdt_turns + 1
        if analysis.anlati == "yeni_bakis" or turns >= EXAMINE_TURNS:
            return go("adim", "düşünceye başka bir açıdan bakıldı")
        return go("inceleme", "düşünceye bakılıyor", turns)
    return go("anlama", "küçük adım konuşuldu", ASKED)
