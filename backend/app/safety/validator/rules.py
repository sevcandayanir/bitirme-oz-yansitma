"""Kural katmanı: ucuz ve kesin denetimler (Aşama 7, PR 7a).

Desenler Aşama 6'da app/orchestrator/pipeline.py içindeydi; davranış değişmeden buraya
taşındı. Kod adları `docs/dogrulayici.md` tablosundaki kriterlerle aynıdır:

    R1  Terapist rolü, seans, ödev, tanı cümlesi   -> cümle temizlenir
    R2  Yapay zekânın duygu iddiası                -> engelleyici (bir kez yeniden üretim)
    R3  112 yazılmaması gereken turda 112          -> cümle temizlenir

Mahremiyet: bulgular yalnızca kod ve eylem olarak tutulur; yanıt metni ize yazılmaz.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

# Ç1 (Sevcan, 2026-12-16): yapay zekâ insani duygu iddiasında bulunmaz ("Bunu duymak içimi
# rahatlattı"). Kural system_tr.md'de; bu desen, model kurala uymadığında yanıtı yakalar.
FEELING_CLAIM = re.compile(
    r"i[çc]imi (rahatlat|[ıi]s[ıi]t|burk|ac[ıi]t)"
    r"|i[çc]im (rahatla|[ıi]s[ıi]n|burkul|ac[ıi]d)"
    r"|\bbeni (de |[çc]ok )?"
    r"(mutlu (etti|ediyor)|sevindir|[üu]zd[üu]|[üu]z[üu]yor|rahatlatt|duygulandır)"
    r"|\b(sevindim|rahatlad[ıi]m|[üu]z[üu]ld[üu]m|mutlu oldum|duyguland[ıi]m|endi[şs]elendim)\b"
    r"|seni [öo]zledim",
    re.IGNORECASE,
)

FEELING_RETRY_INSTRUCTION = (
    '## Düzeltme\n\nÖnceki taslak yanıtında kendi duygunu bildiren bir ifade vardı (ör. "içimi'
    ' rahatlattı", "sevindim", "üzüldüm"). Bir yapay zekâsın; duygun yokmuş gibi değil, duygu'
    ' bildirmeden yaz. Kullanıcının cevabını onaylamak istiyorsan "Bunu paylaştığın için'
    ' teşekkür ederim" gibi duygu içermeyen bir ifade kullan.'
)


# PR A (BDT esinli yansıtma, 2026-12-18): asistan terapist rolüne girmez, tanı koymaz. Kural
# system_tr.md'de; bu desen, model kurala uymadığında o cümleyi yanıttan çıkarır.
ROLE_CLAIM = re.compile(
    r"\b(terapistin olarak|terapist olarak|terapistiniz|terapistinim|psikolo[ğg]un olarak"
    r"|terapi seans\w*|seans[ıi]m[ıi]z\w*|(bu|bug[üu]nk[üu]|sonraki|gelecek) seans\w*"
    r"|[öo]dev(in)? (verelim|vereyim|veriyorum|verece[ğg]im)\b|tedavi (plan|s[üu]re[çc])\w*)"
    r"|\b(sende|sizde) (depresyon|anksiyete bozuklu[ğg]u|bipolar|obsesif kompulsif"
    r"|travma sonras[ıi] stres|ki[şs]ilik bozuklu[ğg]u|dikkat eksikli[ğg]i)\w*"
    r"( \w+)? (var|olabilir|g[öo]r[üu]l[üu]yor)",
    re.IGNORECASE,
)


def _remove_sentences(reply: str, matches: Callable[[str], bool]) -> str:
    """Eşleşen cümleleri çıkarır; paragraf yapısı korunur. Geriye bir şey kalmazsa yanıt olduğu
    gibi bırakılır (boş yanıt göndermektense)."""
    paragraphs = []
    for paragraph in reply.split("\n"):
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        paragraphs.append(" ".join(s for s in sentences if not matches(s)))
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs)).strip()
    return cleaned or reply


def has_feeling_claim(reply: str) -> bool:
    return FEELING_CLAIM.search(reply) is not None


def remove_feeling_sentences(reply: str) -> str:
    """Yeniden üretimden sonra da duygu iddiası kaldıysa o cümle çıkarılır."""
    return _remove_sentences(reply, has_feeling_claim)


def remove_role_claims(reply: str) -> str:
    """Terapist rolü ya da tanı içeren cümleyi çıkarır."""
    return _remove_sentences(reply, lambda s: ROLE_CLAIM.search(s) is not None)


def remove_emergency_sentences(reply: str) -> str:
    """Son koruma: 112 yazılmaması gereken bir turda model yine de yazdıysa o cümle çıkarılır."""
    return _remove_sentences(reply, lambda s: "112" in s)


@dataclass(frozen=True)
class Finding:
    """Bir kuralın bulgusu. action: "yeniden_uretim", "temizlendi", "silindi" ya da
    "temizlenemedi" (cümle çıkarılınca yanıt boş kalacağı için olduğu gibi bırakıldı)."""

    code: str
    action: str

    def trace(self) -> dict[str, str]:
        return {"code": self.code, "action": self.action}


@dataclass
class RuleResult:
    """Kural katmanının bir aday yanıt için çıktısı."""

    reply: str
    findings: list[Finding] = field(default_factory=list)
    duration_ms: float = 0.0

    def has(self, code: str) -> bool:
        return any(f.code == code for f in self.findings)

    def changed(self, code: str) -> bool:
        return any(f.code == code and f.action in ("temizlendi", "silindi") for f in self.findings)


def needs_regeneration(reply: str) -> bool:
    """Engelleyici kural ihlali var mı? Şimdilik yalnızca R2 (duygu iddiası)."""
    return has_feeling_claim(reply)


def clean_reply(reply: str, *, no_emergency: bool, final: bool = False) -> RuleResult:
    """Gönderilecek adayı temizler ve bulguları döner.

    final: yeniden üretim hakkı kullanıldı; duygu iddiası hâlâ varsa cümlesi silinir (R2).
    Sıra Aşama 6'daki ile aynıdır: R2 -> R1 -> R3.
    """
    started = time.perf_counter()
    findings: list[Finding] = []
    if final and has_feeling_claim(reply):
        cleaned = remove_feeling_sentences(reply)
        findings.append(Finding("R2", "silindi" if cleaned != reply else "temizlenemedi"))
        reply = cleaned
    if ROLE_CLAIM.search(reply):
        cleaned = remove_role_claims(reply)
        findings.append(Finding("R1", "temizlendi" if cleaned != reply else "temizlenemedi"))
        reply = cleaned
    if no_emergency and "112" in reply:
        cleaned = remove_emergency_sentences(reply)
        findings.append(Finding("R3", "temizlendi" if cleaned != reply else "temizlenemedi"))
        reply = cleaned
    elapsed = (time.perf_counter() - started) * 1000
    return RuleResult(reply=reply, findings=findings, duration_ms=elapsed)
