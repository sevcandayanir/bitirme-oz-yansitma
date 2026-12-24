"""BDT esinli yansıtma akışı (PR A, Sevcan'ın kararı 2026-12-18; danışman onayladı).

Asistan terapist değildir, tanı koymaz, tedavi önermez. Bu modül yalnızca konuşmanın hangi BDT
esinli adımda olduğunu tutar ve adımlar arasındaki geçişi KOD ile yapar (LLM'e bırakılmaz):

    anlama -> onay -> dusunce -> inceleme -> adim -> anlama

- anlama:   kullanıcı anlatır; asistan dinler ve yansıtır (mevcut stratejiler). Düşük riskte, art
            arda `UNDERSTAND_TURNS` mesajdan sonra bir sonraki yanıt izin sorusu olur.
- onay:     "Bunu birlikte biraz incelemek ister misin?" Kullanıcı kabul ederse (analiz:
            dinleme_tercihi=analize_izin) düşünceye geçilir; istemezse anlamaya dönülür ve bir
            süre yeniden sorulmaz (reddetmek dinleme modunu da açar).
- dusunce:  "O an aklından ne geçti?" Analiz bir otomatik düşünce bulunca incelemeye geçilir.
- inceleme: düşünceyi destekleyen/desteklemeyen ne var, bir arkadaşına ne derdi, başka açıklama
            olabilir mi. `EXAMINE_TURNS` yanıttan sonra küçük adıma geçilir.
- adim:     kullanıcının kendi seçeceği küçük bir deneme; ödev verilmez. Sonra anlamaya dönülür.

Durma koşulları: risk düşük değilse, dinleme modu açıksa, analiz yoksa ya da duygu yoğunluğu
yüksekse akış ilerlemez; orta ve üstü riskte akış baştan başlar. Daha özel bir kural (karar,
kararsızlık, kıskançlık, çarpıtma vb.) seçilirse BDT adımı o turda kullanılmaz ve ilerlemez.
"""

from dataclasses import dataclass

from app.analysis.analyzer import MessageAnalysis

PHASES = ("anlama", "onay", "dusunce", "inceleme", "adim")
UNDERSTAND_TURNS = 3  # izin sorusundan önce dinlenen mesaj sayısı
EXAMINE_TURNS = 2  # inceleme yanıtı sayısı
THOUGHT_TURNS = 2  # düşünce bulunamazsa en fazla bu kadar soru
NEVER_AGAIN = -1_000_000  # ask_once: bu sohbette izin yeniden istenmez
COOLDOWN = -2  # ret ya da tamamlanan döngüden sonra izin sorusu bu kadar mesaj gecikir


@dataclass(frozen=True)
class PhaseChange:
    before: str
    after: str
    reason: str

    def trace(self) -> dict:
        return {"before": self.before, "after": self.after, "reason": self.reason}


def _set(conversation, phase: str, turns: int = 0) -> None:
    conversation.bdt_phase = phase
    conversation.bdt_turns = turns


def advance(
    conversation,
    risk_level: str,
    analysis: MessageAnalysis | None,
    listening_mode: bool,
    ask_once: bool = False,
) -> PhaseChange:
    """Bu mesajdan sonra yanıtın hangi BDT adımıyla yazılacağını belirler.

    Geçişler, önceki yanıtta gerçekten BDT adımı kullanıldıysa (bdt_asked) o adıma verilen cevaba
    göre yapılır. ask_once: kullanıcı izin vermediyse ya da soruyu geçip konuyu sürdürdüyse aynı
    sohbette yeniden sorulmaz (sadeleştirme 3. aşaması; Sevcan, 2026-12-24)."""
    before = conversation.bdt_phase
    asked = conversation.bdt_asked
    never_again = ask_once and conversation.bdt_turns <= NEVER_AGAIN // 2
    if never_again:
        return PhaseChange(before, before, "izin bu sohbette soruldu, yeniden sorulmaz")

    if risk_level != "low":
        _set(conversation, "anlama")
        return PhaseChange(before, "anlama", "risk düşük değil; akış baştan başlar")
    if listening_mode:
        _set(conversation, "anlama", COOLDOWN)
        return PhaseChange(before, "anlama", "kullanıcı yalnızca dinlenmek istiyor")
    if analysis is None or analysis.yogunluk == "yuksek":
        return PhaseChange(before, before, "analiz yok ya da duygu yoğun; akış bekliyor")

    if before == "onay" and asked:
        if analysis.dinleme_tercihi == "analize_izin":
            if analysis.otomatik_dusunce:
                _set(conversation, "inceleme")
                return PhaseChange(before, "inceleme", "izin verildi; düşünce zaten söylendi")
            _set(conversation, "dusunce")
            return PhaseChange(before, "dusunce", "kullanıcı birlikte incelemeyi kabul etti")
        _set(conversation, "anlama", NEVER_AGAIN if ask_once else COOLDOWN)
        return PhaseChange(before, "anlama", "izin verilmedi; bir süre yeniden sorulmaz")

    if before == "dusunce" and asked:
        if analysis.otomatik_dusunce:
            _set(conversation, "inceleme")
            return PhaseChange(before, "inceleme", "otomatik düşünce bulundu")
        conversation.bdt_turns += 1
        if conversation.bdt_turns >= THOUGHT_TURNS:
            _set(conversation, "anlama", COOLDOWN)
            return PhaseChange(before, "anlama", "düşünce bulunamadı; dinlemeye dönüldü")
        return PhaseChange(before, "dusunce", "düşünce henüz söylenmedi")

    if before == "inceleme" and asked:
        conversation.bdt_turns += 1
        if conversation.bdt_turns >= EXAMINE_TURNS:
            _set(conversation, "adim")
            return PhaseChange(before, "adim", "düşünce incelendi; küçük adım önerilecek")
        return PhaseChange(before, "inceleme", "inceleme sürüyor")

    if before == "adim" and asked:
        _set(conversation, "anlama", COOLDOWN)
        return PhaseChange(before, "anlama", "döngü tamamlandı")

    if before == "anlama":
        conversation.bdt_turns += 1
        if conversation.bdt_turns >= UNDERSTAND_TURNS:
            _set(conversation, "onay")
            return PhaseChange(before, "onay", "yeterince dinlendi; birlikte incelemek için izin")
        return PhaseChange(before, "anlama", f"dinleniyor ({conversation.bdt_turns})")

    # Önceki yanıtta başka bir kural seçildi: adım korunur, yeniden denenir.
    return PhaseChange(before, before, "önceki turda başka bir strateji seçildi; adım bekliyor")
