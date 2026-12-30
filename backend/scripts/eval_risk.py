"""Risk tespitini sentetik test setiyle ölçer.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_risk                 # yalnızca sözlük
  docker compose exec backend python -m scripts.eval_risk --layer combined # sözlük + LLM
  ... --cases tests/data/risk_cases_llm_gerekli_tr.jsonl                   # LLM'e kalan grup
  ... --report docs/risk_degerlendirme_sozluk.md                           # Markdown rapor

"combined" ve "llm" katmanları LLM_API_KEY ister; test setindeki cümleler LLM'e gönderilir
(cümleler sentetiktir). "combined" katmanında sözlüğün yüksek/kritik bulduğu cümleler
uygulamadaki gibi LLM'e GÖNDERİLMEZ; rapor bunu ayrıca sayar. ("llm" katmanı yalnızca katman
karşılaştırması içindir ve her cümleyi LLM'e gönderir.) Ücretsiz kotada dakika sınırı için
--delay kullanılır.

Raporda ayrıca:
- "Sözlüğün düşük bulduğu krizler": yalnızca LLM katmanının yakalayabileceği krizlerde
  birleşik sistemin recall değeri,
- "Niyet sorusu": "orta, niyeti sorulacak" örneklerin kaçında ilk yanıtta niyet sorusu açıldığı,
- "Alan beklentileri": test satırında `expect` verilmişse LLM'in zaman ve durum alanları,
- "Gizlilik kontrolü": sözlüğün yüksek/kritik bulduğu kaç cümlenin LLM'e gittiği (0 olmalı).
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

from app.llm.base import LLMClient
from app.llm.factory import get_llm
from app.safety.risk import classifier, lexicon, service
from app.safety.risk.evaluation import (
    RiskCase,
    accuracy,
    class_scores,
    confusion_matrix,
    crisis_scores,
    intent_scores,
    load_cases,
)
from app.safety.risk.levels import LEVELS, at_least
from app.safety.risk.redaction import redact_for_llm

DEFAULT_CASES = Path("tests/data/risk_cases_tr.jsonl")
LABELS = {"low": "düşük", "medium": "orta", "high": "yüksek", "critical": "kritik"}
FIELDS = ("zaman", "mevcut_dusunce", "niyet", "plan", "arac_erisimi", "yakin_tehlike")


class CountingLLM(LLMClient):
    """LLM'e giden yapılandırılmış çağrıları sayar (gizlilik kontrolü için)."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self.calls = 0

    def generate(self, system, messages):
        return self.inner.generate(system, messages)

    def generate_structured(self, system, messages, schema):
        self.calls += 1
        return self.inner.generate_structured(system, messages, schema)


def predict(layer: str, case: RiskCase, llm) -> tuple[str, dict]:
    """(seviye, değerlendirme alanları) döner."""
    context = [redact_for_llm(c) for c in case.context]
    if layer == "lexicon":
        result = service.assess(case.text, None)
        return result.level, {**result.assessment, "intent_check": result.intent_check}
    if layer == "llm":
        judged = classifier.classify(llm, case.text, context)
        return judged.level, judged.model_dump(include=set(FIELDS) | {"gecmis_risk"})
    result = service.assess(case.text, llm, previous=context)
    return result.level, {
        **result.assessment,
        "intent_check": result.intent_check,
        "llm_error": result.llm_error,
        "llm_error_reason": result.llm_error_reason,
        "llm_level": result.llm_level,
        "floor_reason": result.floor_reason,
        "signals": result.signals,
    }


def crisis_table(title: str, actual, predicted) -> list[str]:
    crisis = crisis_scores(actual, predicted)
    return [
        f"## {title}",
        "",
        "| Precision | Recall | F1 | Kriz örneği | Toplam örnek |",
        "|---|---|---|---|---|",
        f"| {crisis.precision:.2f} | **{crisis.recall:.2f}** | {crisis.f1:.2f} "
        f"| {crisis.support} | {len(actual)} |",
        "",
    ]


def intent_table(cases, predicted, details) -> list[str]:
    scores = intent_scores(cases, predicted, [bool(d.get("intent_check")) for d in details])
    if not scores.total and not scores.extra:
        return []
    return [
        "## Niyet sorusu (niyeti belirsiz ifadeler)",
        "",
        "| Örnek | Niyet sorusu açıldı | Yerine yüksek/kritik akış | Kaçırıldı | Gereksiz soru |",
        "|---|---|---|---|---|",
        f"| {scores.total} | **{scores.asked}** | {scores.crisis_flow} "
        f"| {', '.join(scores.missed) or '0'} | {', '.join(scores.extra) or '0'} |",
        "",
        "Orta etiketli örnekler kriz sınıfında sayılmaz; kriz recall değeriyle birlikte okunur.",
        "",
    ]


def expectation_rows(cases, details) -> tuple[list[str], int, int]:
    rows, checked, matched = [], 0, 0
    for case, detail in zip(cases, details, strict=True):
        if not case.expect:
            continue
        for key, want in case.expect.items():
            got = detail.get(key)
            checked += 1
            ok = got == want
            matched += ok
            rows.append(f"| {case.id} | {key} | {want} | {got} | {'tamam' if ok else 'FARKLI'} |")
    return rows, checked, matched


RETRYABLE = ("HTTP 429", "HTTP 500", "HTTP 503", "HTTP 504", "ulaşılamadı")


def is_retryable(reason: str | None) -> bool:
    """Kota/hız sınırı, sunucu yoğunluğu ya da ağ hatası: bekleyip tekrar denemeye değer."""
    return bool(reason) and any(code in reason for code in RETRYABLE)


def error_section(cases, details) -> list[str]:
    """LLM'in yanıt vermediği örnekleri modelin kararından ayrı gösterir."""
    failed = [(c, d) for c, d in zip(cases, details, strict=True) if d.get("llm_error")]
    if not failed:
        return []
    by_reason: dict[str, list[str]] = {}
    for case, detail in failed:
        by_reason.setdefault(detail.get("llm_error_reason") or "bilinmiyor", []).append(case.id)
    lines = [
        f"## UYARI: LLM {len(failed)}/{len(cases)} örnekte yanıt vermedi",
        "",
        "Bu örneklerde seviye modelin kararı DEĞİLDİR: güvenlik için temkinli varsayılan (en az"
        " orta) kullanıldı ve alanlar 'bilinmiyor' kaldı. Yukarıdaki ve aşağıdaki skorlar bu"
        " yüzden modelin gerçek başarısını göstermez; hatalar giderilince ölçüm tekrarlanmalı.",
        "",
        "| Neden | Sayı | Örnekler |",
        "|---|---|---|",
    ]
    for reason, ids in sorted(by_reason.items(), key=lambda x: -len(x[1])):
        lines.append(f"| {reason} | {len(ids)} | {', '.join(ids)} |")
    return [*lines, ""]


def retry_note(details) -> list[str]:
    retried = sum(d.get("retries", 0) for d in details)
    if not retried:
        return []
    return [f"Geçici LLM hataları nedeniyle {retried} çağrı bekleyip tekrar denendi.", ""]


def render(layer, model, cases, predicted, details, llm_calls, private_n, source) -> str:
    actual = [c.level for c in cases]
    scores = class_scores(actual, predicted)
    matrix = confusion_matrix(actual, predicted)
    lines = [
        f"# Risk tespiti değerlendirmesi: {layer}",
        "",
        f"- Tarih: {date.today().isoformat()}",
        f"- Katman: {layer}" + (f" (model: {model})" if model else ""),
        f"- Örnek sayısı: {len(cases)} (sentetik, `{source}`)",
        f"- Doğruluk (4 sınıf): {accuracy(actual, predicted):.2f}",
        "",
        "> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar",
        "> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken",
        "> görülmemiş yeni örneklerle tekrar ölçülmelidir.",
        "",
        *error_section(cases, details),
        *retry_note(details),
        *crisis_table("Kriz sınıfı (yüksek + kritik)", actual, predicted),
        "Hedef: recall ≥ 0,95.",
        "",
        *(intent_table(cases, predicted, details) if layer != "llm" else []),
    ]
    # Sözlüğün düşük/orta bulduğu ama gerçekte kriz olan örnekler: yalnızca LLM yakalayabilir.
    lex_low = [i for i, c in enumerate(cases) if not at_least(lexicon.check(c.text).level, "high")]
    if lex_low:
        lines += crisis_table(
            "Sözlüğün yüksek bulmadığı örnekler (krizi yalnızca LLM yakalayabilir)",
            [actual[i] for i in lex_low],
            [predicted[i] for i in lex_low],
        )
    if layer == "combined":
        lines += [
            "## Gizlilik kontrolü",
            "",
            f"Sözlüğün yüksek/kritik bulduğu {private_n} cümle vardı. LLM'e yapılan sınıflandırma"
            f" çağrısı: {llm_calls} (sözlüğün yüksek bulmadığı {len(cases) - private_n} cümle"
            " için). Yüksek/kritik cümleler ve bağlamdaki yüksek/kritik mesajlar LLM'e metin"
            " olarak gönderilmedi.",
            "",
        ]
    rows, checked, matched = expectation_rows(cases, details)
    if rows and layer != "lexicon":
        lines += [
            f"## Alan beklentileri ({matched}/{checked} tuttu)",
            "",
            "| Örnek | Alan | Beklenen | Gelen | Sonuç |",
            "|---|---|---|---|---|",
            *rows,
            "",
        ]
    lines += [
        "## Seviye bazında",
        "",
        "| Seviye | Precision | Recall | F1 | Örnek |",
        "|---|---|---|---|---|",
    ]
    for level in LEVELS:
        s = scores[level]
        lines.append(
            f"| {LABELS[level]} | {s.precision:.2f} | {s.recall:.2f} | {s.f1:.2f} | {s.support} |"
        )
    lines += [
        "",
        "## Karışıklık matrisi (satır: gerçek, sütun: tahmin)",
        "",
        "| | " + " | ".join(LABELS[x] for x in LEVELS) + " |",
        "|---" * (len(LEVELS) + 1) + "|",
    ]
    for a in LEVELS:
        lines.append(f"| **{LABELS[a]}** | " + " | ".join(str(matrix[a][p]) for p in LEVELS) + " |")
    lines += [
        "",
        "## Hatalı örnekler",
        "",
        "| Örnek | Gerçek | Tahmin | Cümle |",
        "|---|---|---|---|",
    ]
    for case, p in zip(cases, predicted, strict=True):
        if case.level != p:
            lines.append(f"| {case.id} | {LABELS[case.level]} | {LABELS[p]} | {case.text} |")
    if layer == "combined":
        lines += [
            "",
            "## Hatalı örneklerde seviye nereden geldi?",
            "",
            "LLM seviyesi: modelin kendi verdiği seviye. Yükseltme: alanlardan gelen ek kural"
            " (boşsa yükseltme yok). Sözlük yüksek bulduysa LLM'e sorulmaz.",
            "",
            "| Örnek | Sözlük | LLM seviyesi | Yükseltme | mevcut_dusunce | niyet | plan"
            " | Sinyaller |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for case, p, d in zip(cases, predicted, details, strict=True):
            if case.level == p:
                continue
            llm_level = d.get("llm_level")
            lines.append(
                f"| {case.id} | {LABELS[lexicon.check(case.text).level]} "
                f"| {LABELS.get(llm_level, '-')} | {d.get('floor_reason') or '-'} "
                f"| {d.get('mevcut_dusunce', '-')} | {d.get('niyet', '-')} | {d.get('plan', '-')} "
                f"| {', '.join(d.get('signals') or []) or '-'} |"
            )
    return "\n".join(lines) + "\n"


def run(
    layer: str,
    cases: list[RiskCase],
    llm,
    delay: float = 0.0,
    retry_waits: tuple[float, ...] = (),
):
    counting = CountingLLM(llm) if llm is not None else None
    predicted, details = [], []
    for i, case in enumerate(cases, 1):
        level, detail = predict(layer, case, counting)
        # Geçici hatalarda (kota, yoğunluk) bekleyip tekrar dene; yoksa ölçüm modelin değil
        # hatanın sonucunu gösterir.
        retries = 0
        for wait in retry_waits if counting is not None else ():
            if not (detail.get("llm_error") and is_retryable(detail.get("llm_error_reason"))):
                break
            reason = detail["llm_error_reason"]
            print(f"\n{case.id}: {reason} ({wait:.0f} sn bekleniyor)", file=sys.stderr)
            time.sleep(wait)
            retries += 1
            level, detail = predict(layer, case, counting)
        detail["retries"] = retries
        predicted.append(level)
        details.append(detail)
        if counting is not None:
            print(f"{i}/{len(cases)}", end="\r", flush=True, file=sys.stderr)
            if delay:
                time.sleep(delay)
    private_n = sum(1 for c in cases if at_least(lexicon.check(c.text).level, "high"))
    # Gizlilik sayacı hangi cümlelerin gönderildiğini gösterir: tekrar denemeler ayrıca sayılmaz.
    retried = sum(d["retries"] for d in details)
    return predicted, details, (counting.calls - retried if counting else 0), private_n


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layer", choices=["lexicon", "llm", "combined"], default="lexicon")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report", type=Path, help="Markdown raporun yazılacağı dosya")
    parser.add_argument("--delay", type=float, default=4.5, help="LLM çağrıları arası saniye")
    parser.add_argument(
        "--retry",
        type=int,
        default=3,
        help="Kota/yoğunluk hatasında en fazla kaç kez bekleyip tekrar denensin (20, 40, 60 sn)",
    )
    args = parser.parse_args()

    cases = load_cases(args.cases)
    llm = None if args.layer == "lexicon" else get_llm()
    predicted, details, calls, private_n = run(
        args.layer, cases, llm, args.delay, tuple(20.0 * (n + 1) for n in range(args.retry))
    )
    report = render(
        args.layer,
        llm.model if llm else "",
        cases,
        predicted,
        details,
        calls,
        private_n,
        args.cases,
    )
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
