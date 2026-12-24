"""Yanıt denetiminin akışı (Aşama 7): üret, denetle, bir kez yeniden üret, yedek yanıt.

Bir turda en fazla iki aday üretilir ve ikisi de aynı kurallardan geçer. İkinci adayda da
engelleyici bulgu varsa ya da yeniden üretim çağrısı hata verirse stratejiye uygun yedek yanıt
gider; denetimden kalan bir aday hiçbir durumda gönderilmez.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult
from app.safety.validator import rules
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
    "R11": (
        "Hazır tavsiye verdin. Ne yapacağını ya da ne diyeceğini söyleme; anlattığını duyduğunu"
        " göster ve konuşmayı onun söylediği üzerinden sürdür."
    ),
    "R12": (
        "Yanıtın kullanıcının sözünü geri okuyordu. Söylediğini tekrar etme; onun yazmadığı bir şey"
        " söyle."
    ),
    "R7": "Kullanıcı adına kesin karar verdin. Ne yapması gerektiğini söyleme; karar ona ait.",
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

    @property
    def rules_ms(self) -> float:
        return round(sum(a.duration_ms for a in self.attempts), 2)

    def trace(self) -> dict[str, Any]:
        """Karar izi: yalnızca kodlar ve sonuç; yanıt metni yazılmaz."""
        data: dict[str, Any] = {
            "checked": True,
            "layers": ["kural"],
            "attempts": len(self.attempts),
            "result": self.outcome,
            "findings": [
                {"attempt": number, **finding.trace()}
                for number, attempt in enumerate(self.attempts, start=1)
                for finding in attempt.findings
            ],
            "judge": {"called": False},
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
                "Fazla soru sordun. En fazla "
                + ("bir" if ctx.question_limit == 1 else str(ctx.question_limit))
                + " soru sor."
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
) -> ValidatedReply:
    """Denetimden geçmiş yanıtı döner. prepare, ham LLM metnine denetimden önce uygulanır.

    İlk üretim hata verirse LLMError yükselir (çağıran LLM hatası mesajını gösterir)."""

    user_text = next((m.content for m in reversed(history) if m.role == "user"), None)

    def attempt(instructions: str) -> tuple[LLMResult, rules.RuleResult, int]:
        started = time.perf_counter()
        result = llm.generate(instructions, history)
        elapsed = round((time.perf_counter() - started) * 1000)
        return result, rules.check_rules(prepare(result.text), ctx, user_text), elapsed

    result, checked, generation_ms = attempt(system)
    if not checked.blocked:
        cleaned = any(f.action == rules.CLEANED for f in checked.findings)
        return ValidatedReply(
            reply=checked.reply,
            result=result,
            outcome="temizlendi" if cleaned else "gecti",
            attempts=[checked],
            generation_ms=generation_ms,
        )

    attempts = [checked]
    retry_error = None
    started = time.perf_counter()
    try:
        correction = correction_instruction(checked.findings, ctx)
        result, checked, _ = attempt(f"{system}\n\n{correction}")
        blocking = [f for f in checked.findings if f.blocking]
        if ctx.clean_questions and blocking and all(f.code == "R8" for f in blocking):
            cleaned = rules.without_extra_questions(checked.reply, ctx.question_limit)
            if cleaned is not None:
                checked.reply = cleaned
                checked.findings = [
                    rules.Finding("R8", rules.CLEANED) if f.code == "R8" else f
                    for f in checked.findings
                ]
        if blocking and all(f.code == "R12" for f in blocking):
            # Tekrar bir güvenlik sorunu değildir; hazır yedek metin bundan daha kötü olurdu.
            checked.findings = [
                rules.Finding("R12", rules.MILD) if f.code == "R12" else f for f in checked.findings
            ]
        attempts.append(checked)
    except LLMError as exc:
        retry_error = str(exc)
    generation_ms += round((time.perf_counter() - started) * 1000)

    if retry_error is None and not checked.blocked:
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
    )
