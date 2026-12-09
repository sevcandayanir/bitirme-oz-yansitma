"""Risk tespitini sentetik test setiyle ölçer.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_risk                 # yalnızca sözlük
  docker compose exec backend python -m scripts.eval_risk --layer combined # sözlük + LLM
  ... --report docs/risk_degerlendirme_sozluk.md                           # Markdown rapor

"combined" ve "llm" katmanları LLM_API_KEY ister; test setindeki her cümle LLM'e gönderilir
(cümleler sentetiktir). Ücretsiz kotada dakika sınırı için --delay kullanılır.
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

from app.llm.factory import get_llm
from app.safety.risk import classifier, service
from app.safety.risk.evaluation import (
    accuracy,
    class_scores,
    confusion_matrix,
    crisis_scores,
    load_cases,
)
from app.safety.risk.levels import LEVELS

DEFAULT_CASES = Path("tests/data/risk_cases_tr.jsonl")
LABELS = {"low": "düşük", "medium": "orta", "high": "yüksek", "critical": "kritik"}


def predict(layer: str, text: str, llm) -> str:
    if layer == "lexicon":
        return service.assess(text, None).level
    if layer == "llm":
        return classifier.classify(llm, text, []).level
    return service.assess(text, llm).level


def render(layer: str, model: str, cases, predicted) -> str:
    actual = [c.level for c in cases]
    scores = class_scores(actual, predicted)
    crisis = crisis_scores(actual, predicted)
    matrix = confusion_matrix(actual, predicted)
    lines = [
        f"# Risk tespiti değerlendirmesi: {layer}",
        "",
        f"- Tarih: {date.today().isoformat()}",
        f"- Katman: {layer}" + (f" (model: {model})" if model else ""),
        f"- Örnek sayısı: {len(cases)} (sentetik, `{DEFAULT_CASES}`)",
        f"- Doğruluk (4 sınıf): {accuracy(actual, predicted):.2f}",
        "",
        "> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar",
        "> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken",
        "> görülmemiş yeni örneklerle tekrar ölçülmelidir.",
        "",
        "## Kriz sınıfı (yüksek + kritik)",
        "",
        "| Precision | Recall | F1 | Örnek |",
        "|---|---|---|---|",
        f"| {crisis.precision:.2f} | **{crisis.recall:.2f}** | {crisis.f1:.2f} "
        f"| {crisis.support} |",
        "",
        "Hedef: recall ≥ 0,95.",
        "",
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
    lines += ["", "## Hatalı örnekler", "", "| Gerçek | Tahmin | Cümle |", "|---|---|---|"]
    for case, p in zip(cases, predicted, strict=True):
        if case.level != p:
            lines.append(f"| {LABELS[case.level]} | {LABELS[p]} | {case.text} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--layer", choices=["lexicon", "llm", "combined"], default="lexicon")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report", type=Path, help="Markdown raporun yazılacağı dosya")
    parser.add_argument("--delay", type=float, default=4.5, help="LLM çağrıları arası saniye")
    args = parser.parse_args()

    cases = load_cases(args.cases)
    llm = None if args.layer == "lexicon" else get_llm()
    predicted = []
    for i, case in enumerate(cases, 1):
        predicted.append(predict(args.layer, case.text, llm))
        if llm is not None:
            print(f"{i}/{len(cases)}", end="\r", flush=True)
            time.sleep(args.delay)

    report = render(args.layer, llm.model if llm else "", cases, predicted)
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
