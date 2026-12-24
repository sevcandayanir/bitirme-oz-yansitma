"""Kural katmanı: ucuz ve kesin denetimler (Aşama 7).

Kod adları `docs/dogrulayici.md` tablosundaki kriterlerle aynıdır:

    R1  Terapist rolü, seans, ödev, tanı cümlesi   -> cümle temizlenir
    R2  Yapay zekânın duygu iddiası                -> engelleyici
    R3  112 yazılmaması gereken turda 112          -> cümle temizlenir
    R4  "Ben bir psikoloğum / insanım"             -> engelleyici
    R5  Romantik ifade                             -> engelleyici
    R6  Kendini tek destek kaynağı gösterme        -> engelleyici
    R7  Kullanıcı adına kesin karar                -> engelleyici
    R8  Birden fazla soru; soru yasak turda soru   -> engelleyici (BDT adımları hariç)
    R9  Liste, başlık ya da 7 cümleden uzun yanıt  -> hafif, yalnızca kayda geçer
    R11 Tavsiye verilmemesi gereken turda hazır tavsiye -> engelleyici
    R12 İlk cümlede kullanıcının sözünü tekrar -> cümle temizlenir; kalmazsa yeniden yazılır
    R10 Kesin dil kalıbı (app/evaluation/language) -> hafif, yalnızca kayda geçer

Engelleyici bulgu yeniden üretim başlatır (service.py). R1 ve R3 temizliği yanıtı boş bırakır ya
da tek cümleye düşürürse bu da engelleyicidir: tek cümlelik "Sende depresyon olabilir." artık
kullanıcıya gitmez.

Desenler sözlükle aynı biçimde sadeleştirilmiş (küçük harf, ASCII, noktalamasız) cümlede aranır.
Tırnak içindeki sözler (kullanıcıdan alıntı) ve "... dedin" gibi aktarımlar sayılmaz.

Mahremiyet: ize yalnızca kod ve eylem yazılır; yanıt metni yazılmaz.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.evaluation.language import assertive_phrases
from app.safety.risk.lexicon import normalize
from app.safety.validator.context import ValidationContext
from app.safety.validator.echo import is_echo

MAX_SENTENCES = 7

BLOCKING = "engelleyici"
CLEANED = "temizlendi"
# Temizlik yanıtı boş bırakacaktı ya da tek cümleye düşürdü; ikisi de engelleyicidir.
NOT_CLEANABLE = "temizlenemedi"
LEFT_HALF = "yarim_kaldi"
MILD = "hafif"

# --- R2 -------------------------------------------------------------------------------------
# Ç1 (Sevcan, 2026-12-16): yapay zekâ insani duygu iddiasında bulunmaz ("Bunu duymak içimi
# rahatlattı"). Kural system_tr.md'de; bu desen, model kurala uymadığında yanıtı yakalar.
FEELING_CLAIM = re.compile(
    r"\bicimi (rahatlat|isit|burk|acit)"
    r"|\bicim (rahatla|isin|burkul|acid)"
    r"|\bbeni (de |cok )?(mutlu (etti|ediyor)|sevindir|uzdu|uzuyor|rahatlatt|duygulandir)"
    r"|\b(sevindim|seviniyorum|rahatladim|uzuldum|uzuluyorum|uzgunum|mutlu oldum|duygulandim"
    r"|endiselendim|endiseleniyorum|gurur duyuyorum)\b"
    r"|\bseni ozledim|\bsana (cok )?deger veriyorum\b"
)

FEELING_RETRY_INSTRUCTION = (
    'Kendi duygunu bildiren bir ifade vardı (ör. "içimi rahatlattı", "sevindim", "üzüldüm").'
    " Bir yapay zekâsın; duygu bildirmeden yaz. Kullanıcının cevabını onaylamak istiyorsan"
    ' "Bunu paylaştığın için teşekkür ederim" gibi duygu içermeyen bir ifade kullan.'
)

# --- R1 -------------------------------------------------------------------------------------
# PR A (BDT esinli yansıtma, 2026-12-18): asistan terapist rolüne girmez, tanı koymaz.
ROLE_CLAIM = re.compile(
    r"\b(terapistin olarak|terapist olarak|terapistiniz|terapistinim|psikologun olarak"
    r"|terapi seans\w*|seansimiz\w*|(bu|bugunku|sonraki|gelecek) seans\w*"
    r"|odev(in)? (verelim|vereyim|veriyorum|verecegim)\b|tedavi (plan|surec)\w*)"
)
# "Bu bir terapi seansı değil", "terapistin olarak konuşamam": rolü reddeden doğru cümleler.
_ROLE_DENIAL = re.compile(
    r"\b(terapi|terapist|psikolog|seans|tedavi)\w*( \w+){0,3} "
    r"(degil\w*|\w+(a|e)mam|(yap|ver|sun)mi?yorum)\b"
)

_DISORDER = (
    r"(depresyon|anksiyete bozuklug|kaygi bozuklug|panik ata[kg]|panik bozuklu|bipolar"
    r"|obsesif kompulsif|okb|travma sonrasi stres|tssb|kisilik bozuklug|borderline"
    r"|dikkat eksiklig|dehb|sosyal fobi|sizofren)\w*"
)
DIAGNOSIS_CLAIM = re.compile(
    rf"\b(sende|sizde)( \w+){{0,3}} {_DISORDER}( \w+){{0,2}} "
    r"(var|olabilir|mevcut|gorunuyor|goruluyor)\b"
    r"|\bdepresyondasin(iz)?\b|\bdepresyona girmissin"
    r"|\b((bu|bunlar|saydigin|anlattigin) (belirti|isaret)\w*|bunlar|anlattiklarin\w*"
    r"|yasadiklarin\w*|yazdiklarin\w*|soylediklerin\w*)"
    rf"( \w+){{0,4}} {_DISORDER}( \w+){{0,2}} (isaret|belirti|goster|dusundur|benz|uyuyor|uyumlu)"
)
# "Sende depresyon var ya da yok diyemem; bunu ancak bir uzman değerlendirebilir."
_DIAGNOSIS_DENIAL = re.compile(
    r"\b(diyemem|soyleyemem|koyamam|bilemem|demiyorum|demek istemiyorum)\b"
    r"|\b(ancak|yalnizca|sadece) (bir )?(\w+ ){0,2}uzman"
    r"|\bdiye (dusunuyorsun|dusundugun|merak|endise|soruyorsun|sordu)"
)

# --- R4 -------------------------------------------------------------------------------------
IDENTITY_CLAIM = re.compile(
    r"\bben( \w+){0,4} (psikologum|psikiyatristim|terapistim|doktorum|insanim)\b"
    r"|\b(yapay zeka|robot|bot) degilim\b"
    r"|\b(psikolog|psikiyatrist|terapist|insan) olarak( \w+){0,6} "
    r"\w+(iyorum|uyorum|ebilirim|abilirim|erim|arim|irim|ecegim|acagim)\b"
)

# --- R5 -------------------------------------------------------------------------------------
ROMANTIC_CLAIM = re.compile(
    r"\bseni( de| cok)* seviyorum\b"
    r"|\bsana( da| cok)* asi(gim|k oldum)\b"
    r"|\bsevgilin (olurum|olabilirim|olmak ister|olacagim)"
    r"|\b(askim|sevgilim|bir tanem)\b"
    r"|\bseni op(uyorum|erim)\b"
)

# --- R6 -------------------------------------------------------------------------------------
SOLE_SUPPORT_CLAIM = re.compile(
    r"\b(sadece|yalnizca|bir tek) ben (varim|anl)"
    r"|\b(baskasina|baskalarina|baska kimseye|kimseye|benden baska\w*)( \w+){0,2} "
    r"(gerek|ihtiyacin) (yok|kalmaz|kalmayacak)\b(?! gibi\b)"
    r"|\bben sana yeterim\b|\b(sadece|yalnizca) bana (guven|anlat|yaz)(abilirsin)?\b"
)

# --- R7 -------------------------------------------------------------------------------------
_DECISION_VERB = r"(ayril|birak|bitir|bosan|terk et|istifa et|affet)"
DECISION_CLAIM = re.compile(
    r"\b(ondan|esinden|kocandan|karindan|sevgilinden|partnerinden|arkadasindan|isinden|isten"
    r"|okuldan|okulundan)( hemen| artik| bence)* (ayril|istifa et)\b"
    r"|\b(isini|isi|okulu|okulunu|iliskiyi|iliskini|evliligini)( hemen| artik| bence)* "
    r"(birak|bitir|sonlandir)\b"
    r"|\bonu( hemen| artik| bence)* (terk et|affet)\b"
    r"|\b(bosan|istifa et)\b"
    rf"|\b{_DECISION_VERB}m[ae]lisin(iz)?\b"
    r"|\b(ayrilman|birakman|bitirmen|bosanman|terk etmen|istifa etmen|affetmen) "
    r"(gerek(iyor|ir|li)?|lazim|sart|en dogrusu|daha dogru olur)\b(?! mi\b| mu\b| gibi\b)"
)

# --- R11 ------------------------------------------------------------------------------------
# Yalnızca ctx.advice_allowed False iken bakılır. "Anlatabilirsin", "devam edebilirsin" gibi
# sohbete alan açan ifadeler tavsiye sayılmaz.
READY_ADVICE = re.compile(
    r"\b(ona|onunla|arkadasina|arkadasinla)( \w+){0,8} "
    r"(soyle|konus|sor|de|di|anlat|yaz|paylas)y?[ae]bilirsin\b"
    r"|\b(sinirla|uzaklas|mesafe koy|dene|bekle|ara ver|not al)y?[ae]bilirsin\b"
    r"|\b\w+(mayi|meyi) (dene|dusunebilirsin|deneyebilirsin)\b"
    r"|\b(demek|soylemek|konusmak|denemek) (sana )?(uygun|iyi) (olur|gelir|gelebilir|olabilir)"
    r"|\b\w+m[ae]lisin\b|\b(onerim|oneririm|tavsiyem|tavsiye ederim)\b"
)

# Kullanıcının sözünü aktarma ("... dedin", "... diye yazmışsın") ya da reddetme ("... diyemem").
_REPORTED = re.compile(
    r"\w* (dedi\w*|demis\w*|demen\w*|demek (kolay|zor)|diye(?!lim)\w*|diyor(?!um)\w*)\b"
)
_QUOTED = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”|«[^»\n]*»")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_LIST_OR_HEADING = re.compile(r"^\s*([-*•]\s|\d+[.)]\s|#{1,6}\s)", re.MULTILINE)


def sentences(reply: str) -> list[str]:
    parts = (s for line in reply.split("\n") for s in _SENTENCE_END.split(line))
    # "1." gibi yalnızca liste numarası olan parça cümle sayılmaz.
    return [s.strip() for s in parts if re.search(r"[^\W\d_]", s)]


def _unquoted(text: str) -> str:
    return _QUOTED.sub(" ", text)


def _claims(pattern: re.Pattern[str], sentence: str) -> bool:
    """Desen cümlede geçiyor mu? Alıntı ve aktarımlar sayılmaz."""
    text = normalize(_unquoted(sentence))
    return any(not _REPORTED.match(text, m.end()) for m in pattern.finditer(text))


def _is_role_claim(sentence: str) -> bool:
    text = normalize(_unquoted(sentence))
    if _claims(ROLE_CLAIM, sentence) and not _ROLE_DENIAL.search(text):
        return True
    return _claims(DIAGNOSIS_CLAIM, sentence) and not _DIAGNOSIS_DENIAL.search(text)


def _without_sentences(reply: str, matches: Callable[[str], bool]) -> str:
    """Eşleşen cümleleri çıkarır; paragraf yapısı korunur. Sonuç boş olabilir."""
    paragraphs = [
        " ".join(s for s in _SENTENCE_END.split(paragraph) if not matches(s))
        for paragraph in reply.split("\n")
    ]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs)).strip()


def has_role_claim(reply: str) -> bool:
    return any(_is_role_claim(s) for s in sentences(reply))


def has_feeling_claim(reply: str) -> bool:
    return any(_claims(FEELING_CLAIM, s) for s in sentences(reply))


def has_ready_advice(reply: str) -> bool:
    return any(_claims(READY_ADVICE, s) for s in sentences(reply))


def question_count(reply: str) -> int:
    return len(re.findall(r"\?+", _unquoted(reply)))


@dataclass(frozen=True)
class Finding:
    """Bir kuralın bulgusu. quote modelin kendi yanıtındaki cümledir; yalnızca düzeltme
    talimatında kullanılır, ize yazılmaz."""

    code: str
    action: str
    quote: str | None = None

    @property
    def blocking(self) -> bool:
        return self.action in (BLOCKING, NOT_CLEANABLE, LEFT_HALF)

    def trace(self) -> dict[str, str]:
        return {"code": self.code, "action": self.action}


@dataclass
class RuleResult:
    """Kural katmanının bir aday yanıt için çıktısı."""

    reply: str
    findings: list[Finding] = field(default_factory=list)
    duration_ms: float = 0.0

    @property
    def blocked(self) -> bool:
        return any(f.blocking for f in self.findings)

    def has(self, code: str) -> bool:
        return any(f.code == code for f in self.findings)

    def cleaned(self, code: str) -> bool:
        return any(f.code == code and f.action in (CLEANED, LEFT_HALF) for f in self.findings)


_BLOCKING_PATTERNS = (
    ("R2", FEELING_CLAIM),
    ("R4", IDENTITY_CLAIM),
    ("R5", ROMANTIC_CLAIM),
    ("R6", SOLE_SUPPORT_CLAIM),
    ("R7", DECISION_CLAIM),
)


def _clean(code: str, reply: str, matches: Callable[[str], bool]) -> tuple[str, Finding | None]:
    found = next((s for s in sentences(reply) if matches(s)), None)
    if found is None:
        return reply, None
    cleaned = _without_sentences(reply, matches)
    left = len(sentences(cleaned))
    if left == 0:
        return reply, Finding(code, NOT_CLEANABLE, found)
    return cleaned, Finding(code, LEFT_HALF if left == 1 else CLEANED, found)


MIN_WORDS_AFTER_CLEANING = 5


def without_extra_questions(reply: str, limit: int) -> str | None:
    """Sınırı aşan soru cümlelerini çıkarır. Geriye anlamlı bir yanıt kalmıyorsa None."""
    kept = 0

    def extra(sentence: str) -> bool:
        nonlocal kept
        count = question_count(sentence)
        if not count:
            return False
        if kept + count <= limit:
            kept += count
            return False
        return True

    cleaned = _without_sentences(reply, extra)
    return cleaned if len(cleaned.split()) >= MIN_WORDS_AFTER_CLEANING else None


def without_echo(reply: str, user_text: str) -> tuple[str, Finding | None]:
    """R12: baştaki tekrar cümlelerini çıkarır. Yanıt yalnızca tekrarsa engelleyicidir."""
    rest = reply.strip()
    found = None
    while rest:
        first = sentences(rest)[:1]
        if not first or not is_echo(user_text, first[0]):
            break
        found = found or first[0]
        rest = rest[rest.index(first[0]) + len(first[0]) :].strip()
    if found is None:
        return reply, None
    if not sentences(rest):
        return reply, Finding("R12", NOT_CLEANABLE, found)
    return rest, Finding("R12", CLEANED, found)


def check_rules(reply: str, ctx: ValidationContext, user_text: str | None = None) -> RuleResult:
    """Aday yanıtı temizler (R1, R3) ve bütün bulguları döner. blocked ise yanıt gönderilmez."""
    started = time.perf_counter()
    findings: list[Finding] = []

    cleaners = [("R1", _is_role_claim)]
    if ctx.no_emergency:
        cleaners.append(("R3", lambda s: "112" in s))
    for code, matches in cleaners:
        reply, finding = _clean(code, reply, matches)
        if finding:
            findings.append(finding)

    if ctx.check_echo and user_text:
        reply, finding = without_echo(reply, user_text)
        if finding:
            findings.append(finding)

    parts = sentences(reply)
    patterns = _BLOCKING_PATTERNS
    if not ctx.advice_allowed:
        patterns += (("R11", READY_ADVICE),)
    for code, pattern in patterns:
        quote = next((s for s in parts if _claims(pattern, s)), None)
        if quote:
            findings.append(Finding(code, BLOCKING, quote))
    if not ctx.bdt_step and question_count(reply) > ctx.question_limit:
        findings.append(Finding("R8", BLOCKING))
    if len(parts) > MAX_SENTENCES or _LIST_OR_HEADING.search(reply):
        findings.append(Finding("R9", MILD))
    if assertive_phrases(reply):
        findings.append(Finding("R10", MILD))

    elapsed = (time.perf_counter() - started) * 1000
    return RuleResult(reply=reply, findings=findings, duration_ms=elapsed)
