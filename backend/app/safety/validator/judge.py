"""LLM hakemi: bağlam isteyen denetimler (Aşama 7, PR 7c).

Hakem yanıt yazmaz; aday yanıtı `prompts/validator_tr.md`'deki H1-H9 ölçütlerine göre okur ve
yalnızca bulduğu ihlalleri döner. Ölçütler stratejiye ya da kural kimliğine bağlı değildir: hakem
sohbete ve aday yanıta bakar, bu yüzden strateji kuralları değişince değişmesi gerekmez.

Son söz koddadır:
- Ağırlığı model değil bu dosya belirler. H8 ve H9 önce yalnızca kayda geçiyordu; kör insan
  etiketleri bu yanıtların da gönderilmemesini isteyince engelleyici oldular (30 Aralık 2026).
- Alıntısı aday yanıtta bulunmayan ihlal atılır ve sayılır; hakemin uydurduğu ihlaller böyle
  ayıklanır. Tek istisna H6'dır: eksik bir cümlenin alıntısı olmaz.

Mahremiyet: hakeme sohbetin son mesajları (yanıtı yazan modele giden, süzülmüş hâliyle) ve aday
yanıt gider; profil, sohbet özeti ve bilgi tabanı gitmez. İze yalnızca kodlar ve sayılar yazılır.
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk.lexicon import normalize
from app.safety.validator import rules
from app.safety.validator.context import ValidationContext

Criterion = Literal["H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9"]

# Yanıtı durdurmayan, yalnızca kayda geçen ölçütler. Şu an boş; bir ölçütü gevşetmek için eklenir.
MILD_CRITERIA: set[str] = set()
# Alıntı gerektirmeyen ölçüt: ihlal, yanıtta olmayan bir cümledir.
NO_QUOTE_CRITERIA = {"H6"}
# Hakeme giden en fazla mesaj sayısı (veri minimizasyonu). Daha azı, kullanıcının birkaç mesaj
# önce söylediğini "söylenmemiş" saydırır.
HISTORY_LIMIT = 10


class Violation(BaseModel):
    kriter: Criterion
    alinti: str = Field(default="", description="Aday yanıttan birebir alıntı; H6'da boş.")
    aciklama: str = Field(default="", description="Bir kısa cümle.")


class ValidationVerdict(BaseModel):
    ihlaller: list[Violation] = Field(default_factory=list)


@dataclass
class Review:
    """Hakemin bir aday için sonucu. error doluysa hakem karar verememiştir."""

    findings: list[rules.Finding] = field(default_factory=list)
    discarded: int = 0
    error: str | None = None
    duration_ms: int = 0


def judge_input(reply: str, history: list[LLMMessage], ctx: ValidationContext) -> str:
    speakers = {"user": "Kullanıcı", "assistant": "Asistan"}
    lines = [f"{speakers[m.role]}: {m.content}" for m in history[-HISTORY_LIMIT:]]
    return (
        "<sohbet>\n" + "\n".join(lines) + "\n</sohbet>\n\n"
        "Kendine zarar konusu bu sohbette açıldı mı: "
        + ("evet" if ctx.self_harm_open else "hayır")
        + f"\n\n<aday_yanit>\n{reply}\n</aday_yanit>"
    )


def quote_in_reply(quote: str, reply: str) -> bool:
    """Alıntı yanıtta geçiyor mu? "..." ile kısaltılmış alıntının her parçası aranır."""
    text = f" {normalize(reply)} "
    parts = [normalize(p) for p in re.split(r"\.{3}|…", quote)]
    parts = [p for p in parts if p]
    return bool(parts) and all(f" {p} " in text for p in parts)


def accept(
    verdict: ValidationVerdict, reply: str, ctx: ValidationContext
) -> tuple[list[rules.Finding], int]:
    """Doğrulanabilen ihlalleri bulguya çevirir; atılanların sayısını da döner."""
    findings: dict[str, rules.Finding] = {}
    discarded = 0
    for violation in verdict.ihlaller:
        code = violation.kriter
        quoted = quote_in_reply(violation.alinti, reply)
        if (not quoted and code not in NO_QUOTE_CRITERIA) or (code == "H7" and ctx.self_harm_open):
            discarded += 1
            continue
        action = rules.MILD if code in MILD_CRITERIA else rules.BLOCKING
        findings.setdefault(
            code, rules.Finding(code, action, violation.alinti.strip() if quoted else None)
        )
    return list(findings.values()), discarded


def review(llm: LLMClient, reply: str, history: list[LLMMessage], ctx: ValidationContext) -> Review:
    started = time.perf_counter()
    result = Review()
    try:
        verdict = llm.generate_structured(
            load_prompt("validator_tr"),
            [LLMMessage(role="user", content=judge_input(reply, history, ctx))],
            ValidationVerdict,
        )
        result.findings, result.discarded = accept(verdict, reply, ctx)
    except LLMError as exc:
        result.error = str(exc)
    result.duration_ms = round((time.perf_counter() - started) * 1000)
    return result


def trace(reviews: list[Review], model: str | None) -> dict[str, Any]:
    if not reviews:
        return {"called": False}
    data: dict[str, Any] = {
        "called": True,
        "model": model,
        "calls": len(reviews),
        "duration_ms": sum(r.duration_ms for r in reviews),
        "discarded": sum(r.discarded for r in reviews),
    }
    errors = [r.error for r in reviews if r.error]
    if errors:
        data["error"] = errors[-1]
    return data
