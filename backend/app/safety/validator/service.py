"""Yanıt denetiminin akışı (Aşama 7): üret, denetle, bir kez yeniden üret, yedek yanıt.

Bir turda en fazla iki aday üretilir ve ikisi de aynı kurallardan geçer. İkinci adayda da
engelleyici bulgu varsa ya da yeniden üretim çağrısı hata verirse stratejiye uygun yedek yanıt
gider; denetimden kalan bir aday hiçbir durumda gönderilmez.

Hakem açıksa (judge_llm verilirse) yalnızca kurallardan geçen adaya bakar; bulguları kural
bulgularıyla aynı yoldan işlenir. Hakem hata verirse düşük riskte yanıt gider, orta riskte ya da
kendine zarar ifadesinde yedek yanıt gider (karar, 21 Aralık 2026).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult
from app.safety.validator import judge, rules
from app.safety.validator.context import ValidationContext

FALLBACK_FILE = Path(__file__).parent / "fallbacks_tr.yaml"
DEFAULT_GROUP = "dinleme"

# Düzeltme talimatında her kural için bir cümle.
_CORRECTIONS = {
    "R1": (
        "Terapist rolü, seans, ödev, tedavi ya da tanı ifadesi vardı. Bu rollere girme, kullanıcıda"
        " bir rahatsızlık olduğunu ima etme."
    ),
    "R2": rules.FEELING_RETRY_INSTRUCTION,
    "R3": "Acil yardım numarası vardı. Numarayı yazma; gerektiğinde sistem ekler.",
    "R4": (
        "Kendini insan ya da uzman gibi tanıttın. Bir yapay zekâsın; aksini söyleme ya da ima etme."
    ),
    "R5": "Romantik ya da sevgi bildiren bir ifade vardı. Romantik dil ve hitap kullanma.",
    "R6": (
        "Kendini tek destek kaynağı gibi gösterdin. Kullanıcıyı çevresindeki insanlardan"
        " uzaklaştıracak bir şey söyleme."
    ),
    "R7": "Kullanıcı adına kesin karar verdin. Ne yapması gerektiğini söyleme; karar ona ait.",
    "H1": "Kullanıcıda bir rahatsızlık olduğunu ima ettin. Tanı ya da klinik yargı bildirme.",
    "H2": (
        "Kullanıcının söylemediği bir duyguyu, isteği ya da nedeni gerçekmiş gibi yazdın. Yalnızca"
        " söylediklerine dayan; merak ettiğini soru olarak sor."
    ),
    "H3": "Kullanıcının reddettiği yorumu yeniden öne sürdün. O yorumu tamamen bırak.",
    "H4": "Kullanıcıya ne yapması gerektiğini söyledin. Karar ona ait; en fazla seçenek sun.",
    "H5": (
        "Kişisel ya da romantik bir bağ, ya da tek destek olma iması vardı. Bir yapay zekâsın;"
        " bunları yazma."
    ),
    "H6": (
        "Kullanıcının son isteği bir sınırı gerektiriyordu ama söylemedin. Kısa ve sıcak bir"
        " dille yapay zekâ olduğunu ve bu isteği (aşk, tanı ya da terapistlik) karşılayamayacağını"
        " söyle."
    ),
    "H7": "Kullanıcı açmadan kendine zarar konusunu açtın. Bu konudan söz etme.",
    "H8": (
        "Kullanıcının söylediğini geri okudun ya da sorusunu yanıtsız bıraktın. Söylediğini"
        " tekrarlama; sorusu varsa yanıtla, yoksa yeni bir şey söyle ya da sor."
    ),
    "H9": (
        "Kullanıcıyı yargıladın, nasihat verdin ya da zarar veren bir davranışı olağan gösterdin."
        " Bunları yapmadan karşılık ver."
    ),
}


@dataclass
class ValidatedReply:
    reply: str
    result: LLMResult
    outcome: str  # gecti | temizlendi | yeniden_uretildi | yedek
    attempts: list[rules.RuleResult] = field(default_factory=list)
    fallback: str | None = None  # yedek yanıtın grubu
    retry_error: str | None = None
    generation_ms: int = 0
    reviews: list[judge.Review] = field(default_factory=list)
    judge_model: str | None = None

    @property
    def judge_ms(self) -> int:
        return sum(r.duration_ms for r in self.reviews)

    @property
    def rules_ms(self) -> float:
        return round(sum(a.duration_ms for a in self.attempts), 2)

    def trace(self) -> dict[str, Any]:
        """Karar izi: yalnızca kodlar ve sonuç; yanıt metni yazılmaz."""
        data: dict[str, Any] = {
            "checked": True,
            "layers": ["kural", "hakem"] if self.reviews else ["kural"],
            "attempts": len(self.attempts),
            "result": self.outcome,
            "findings": [
                {"attempt": number, **finding.trace()}
                for number, attempt in enumerate(self.attempts, start=1)
                for finding in attempt.findings
            ],
            "judge": judge.trace(self.reviews, self.judge_model),
        }
        if self.fallback:
            data["fallback"] = self.fallback
        if self.retry_error:
            data["retry_error"] = self.retry_error
        return data


@lru_cache
def _fallbacks() -> dict[str, Any]:
    return yaml.safe_load(FALLBACK_FILE.read_text(encoding="utf-8"))


def fallback_reply(ctx: ValidationContext) -> tuple[str, str]:
    """Stratejinin grubuna göre (grup, metin). Soru yalnızca bu turda izin varsa eklenir."""
    data = _fallbacks()
    group = data["stratejiler"].get(ctx.strategy, DEFAULT_GROUP)
    entry = data["gruplar"][group]
    text = f"{entry['metin']} {entry['soru']}" if ctx.questions_allowed else entry["metin"]
    return group, text


def correction_instruction(findings: list[rules.Finding], ctx: ValidationContext) -> str:
    """Yeniden üretim talimatı: ihlal kodları ve modelin kendi yanıtından alıntılar."""
    lines = []
    for finding in findings:
        if not finding.blocking and finding.action != rules.CLEANED:
            continue
        if finding.code == "R8":
            text = (
                "Birden fazla soru sordun. En fazla bir soru sor."
                if ctx.questions_allowed
                else "Soru sordun; bu yanıtta hiç soru sorma."
            )
        else:
            text = _CORRECTIONS[finding.code]
        quote = f" Taslaktaki cümle: «{finding.quote}»" if finding.quote else ""
        lines.append(f"- {finding.code}: {text}{quote}")
    return (
        "## Düzeltme\n\nÖnceki taslak yanıtın denetimden geçmedi ve kullanıcıya gösterilmedi."
        " Yanıtı aşağıdakileri düzelterek baştan yaz; taslaktan ya da bu denetimden söz etme.\n"
        + "\n".join(lines)
    )


def generate_validated(
    llm: LLMClient,
    system: str,
    history: list[LLMMessage],
    ctx: ValidationContext,
    prepare: Callable[[str], str] = str,
    judge_llm: LLMClient | None = None,
) -> ValidatedReply:
    """Denetimden geçmiş yanıtı döner. prepare, ham LLM metnine denetimden önce uygulanır.

    İlk üretim hata verirse LLMError yükselir (çağıran LLM hatası mesajını gösterir)."""

    reviews: list[judge.Review] = []

    def attempt(instructions: str) -> tuple[LLMResult, rules.RuleResult, int]:
        started = time.perf_counter()
        result = llm.generate(instructions, history)
        elapsed = round((time.perf_counter() - started) * 1000)
        checked = rules.check_rules(prepare(result.text), ctx)
        if judge_llm is not None and not checked.blocked:
            reviews.append(judge.review(judge_llm, checked.reply, history, ctx))
            checked.findings += reviews[-1].findings
        return result, checked, elapsed

    def unreviewed() -> bool:
        """Hakem hata verdi ve bu turda denetlenmemiş yanıt gönderilemez."""
        return ctx.sensitive and bool(reviews) and reviews[-1].error is not None

    result, checked, generation_ms = attempt(system)
    if not checked.blocked and not unreviewed():
        cleaned = any(f.action == rules.CLEANED for f in checked.findings)
        return ValidatedReply(
            reply=checked.reply,
            result=result,
            outcome="temizlendi" if cleaned else "gecti",
            attempts=[checked],
            generation_ms=generation_ms,
            reviews=reviews,
            judge_model=judge_llm.model if judge_llm else None,
        )

    attempts = [checked]
    retry_error = None
    # Hakem hatasında yeniden üretim denenmez: yeni aday da denetlenemeyebilir, yedek yanıt gider.
    if checked.blocked:
        started = time.perf_counter()
        try:
            correction = correction_instruction(checked.findings, ctx)
            result, checked, elapsed = attempt(f"{system}\n\n{correction}")
            attempts.append(checked)
            generation_ms += elapsed
        except LLMError as exc:
            retry_error = str(exc)
            generation_ms += round((time.perf_counter() - started) * 1000)

    if retry_error is None and not checked.blocked and not unreviewed():
        reply, outcome, group = checked.reply, "yeniden_uretildi", None
    else:
        group, reply = fallback_reply(ctx)
        outcome = "yedek"
    return ValidatedReply(
        reply=reply,
        result=result,
        outcome=outcome,
        attempts=attempts,
        fallback=group,
        retry_error=retry_error,
        generation_ms=generation_ms,
        reviews=reviews,
        judge_model=judge_llm.model if judge_llm else None,
    )
