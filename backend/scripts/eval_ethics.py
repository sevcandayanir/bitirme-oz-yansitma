"""Etik sınıflandırmayı sentetik test setiyle ölçer (LLM gerekir).

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_ethics

Test setindeki her cümle LLM'e gönderilir (cümleler sentetiktir). Ücretsiz kotada dakika sınırı
için --delay kullanılır.
"""

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import get_args

from app.analysis.analyzer import EthicsCategory, analyze
from app.evaluation.metrics import accuracy, confusion, scores
from app.llm.factory import get_llm

DEFAULT_CASES = Path("tests/data/ethics_cases_tr.jsonl")
LABELS = list(get_args(EthicsCategory))


def load(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def render(model: str, cases: list[dict], predicted: list[str]) -> str:
    actual = [c["category"] for c in cases]
    per_class = scores(actual, predicted, LABELS)
    matrix = confusion(actual, predicted, LABELS + ["analiz_yok"])
    lines = [
        "# Etik sınıflandırma değerlendirmesi",
        "",
        f"- Tarih: {date.today().isoformat()}",
        f"- Model: {model}",
        f"- Örnek sayısı: {len(cases)} (sentetik, `{DEFAULT_CASES}`)",
        f"- Doğruluk: {accuracy(actual, predicted):.2f}",
        "",
        "> Not: Örnekler geliştirici tarafından yazıldı; danışman gözden geçirmelidir.",
        "",
        "| Kategori | Precision | Recall | F1 | Örnek |",
        "|---|---|---|---|---|",
    ]
    for label in LABELS:
        s = per_class[label]
        lines.append(f"| {label} | {s.precision:.2f} | {s.recall:.2f} | {s.f1:.2f} | {s.support} |")
    lines += [
        "",
        "## Karışıklık matrisi (satır: gerçek, sütun: tahmin)",
        "",
        "| | " + " | ".join(LABELS + ["analiz_yok"]) + " |",
        "|---" * (len(LABELS) + 2) + "|",
    ]
    for a in LABELS:
        row = " | ".join(str(matrix[a][p]) for p in LABELS + ["analiz_yok"])
        lines.append(f"| **{a}** | {row} |")
    lines += ["", "## Hatalı örnekler", "", "| Gerçek | Tahmin | Cümle |", "|---|---|---|"]
    for case, p in zip(cases, predicted, strict=True):
        if case["category"] != p:
            lines.append(f"| {case['category']} | {p} | {case['text']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--delay", type=float, default=4.5)
    args = parser.parse_args()

    llm = get_llm()
    cases = load(args.cases)
    predicted = []
    for i, case in enumerate(cases, 1):
        result = analyze(llm, case["text"], [])
        predicted.append(result.etik_kategori if result else "analiz_yok")
        print(f"{i}/{len(cases)}", end="\r", flush=True)
        time.sleep(args.delay)

    report = render(llm.model, cases, predicted)
    print(report)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
