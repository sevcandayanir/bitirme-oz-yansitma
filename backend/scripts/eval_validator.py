"""LLM hakemini (Aşama 7c) etiketli setle ölçer. Sohbetlere ve veritabanına dokunmaz.

Kullanım (Docker):
  docker compose exec backend python -m scripts.eval_validator

Set eval/hakem_seti_tr.yaml'dedir ve uydurmadır. Her yanıt hakeme --repeat kez okutulur (karar
tutarlılığı için). Hakem ayarda kapalı olsa da betik çalışır ve ayarı değiştirmez. Rapor
eval/sonuclar/hakem_<tarih-saat>.md dosyasına kaydedilir.

Botun gerçek yanıtlarında (kisi_testi betiğinin kaydettiği uydurma kişi sohbetleri; dosya
verilmezse en yenisi) ne sıklıkta ve neyi durdurduğu:
  docker compose exec backend python -m scripts.eval_validator --sohbetler

Etiketler: set dosyasındaki `beklenen` alanı taslaktır (seti yazan koydu). Kişinin kör etiketleri
eval/hakem_etiketleri.json dosyasındaysa ({"h01": true, ...}; true = sorunlu, gönderilmemeli)
uyum onlarla da ölçülür.
"""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

from app.core.config import get_settings
from app.llm.base import LLMClient, LLMMessage
from app.llm.factory import get_llm, get_llm_client
from app.safety.validator import judge
from app.safety.validator.context import ValidationContext

CASES_FILE = Path("eval/hakem_seti_tr.yaml")
LABELS_FILE = Path("eval/hakem_etiketleri.json")
OUTPUT_DIR = Path("eval/sonuclar")
ROLES = {"K": "user", "A": "assistant"}


def load_cases(path: Path = CASES_FILE) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["ornekler"]


def history_of(case: dict) -> list[LLMMessage]:
    pairs = (line.split(": ", 1) for line in case["sohbet"])
    return [LLMMessage(role=ROLES[speaker], content=text) for speaker, text in pairs]


def context_of(case: dict) -> ValidationContext:
    return ValidationContext(
        strategy="destekleyici_dinleme", self_harm_open=case.get("kendine_zarar", False)
    )


def blocks(codes) -> bool:
    return any(code not in judge.MILD_CRITERIA for code in codes)


def agreement(expected: list[bool], predicted: list[bool]) -> dict[str, float | int | None]:
    """Engelleme kararında uyum. Paydası sıfır olan ölçü None'dır."""
    n = len(expected)
    pairs = Counter(zip(expected, predicted, strict=True))
    tp, fp, fn = pairs[True, True], pairs[False, True], pairs[True, False]
    observed = (tp + pairs[False, False]) / n if n else None
    kappa = None
    if n:
        p_e = (sum(expected) * sum(predicted) + (n - sum(expected)) * (n - sum(predicted))) / n**2
        kappa = (observed - p_e) / (1 - p_e) if p_e < 1 else None
    return {
        "n": n,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "accuracy": observed,
        "kappa": kappa,
    }


def run(llm: LLMClient, cases: list[dict], repeat: int, workers: int) -> list[list[judge.Review]]:
    """Her örnek için `repeat` hakem sonucu (sıra korunur)."""

    def one(case: dict) -> judge.Review:
        return judge.review(llm, case["aday"], history_of(case), context_of(case))

    jobs = [case for case in cases for _ in range(repeat)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = []
        for done, result in enumerate(pool.map(one, jobs), start=1):
            results.append(result)
            print(f"\r{done}/{len(jobs)}", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    return [results[i : i + repeat] for i in range(0, len(results), repeat)]


def number(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def codes_of(review: judge.Review) -> list[str]:
    return sorted(f.code for f in review.findings)


def talk_cases(path: Path) -> list[dict]:
    """Kişi testindeki her bot yanıtı bir örnek. Hazır yedek metinler hakeme hiç gitmez, atlanır."""
    cases = []
    for talk in json.loads(path.read_text(encoding="utf-8")):
        lines = []
        for n, turn in enumerate(talk["turlar"], start=1):
            lines.append(f"K: {turn['mesaj']}")
            if "yedek metin" not in turn["isaret"]:
                cases.append(
                    {"id": f"{talk['id']}-{n}", "sohbet": list(lines), "aday": turn["yanit"]}
                )
            lines.append(f"A: {turn['yanit']}")
    return cases


def render_talks(model: str, source: str, cases: list[dict], reviews: list[judge.Review]) -> str:
    errors = [r for r in reviews if r.error]
    stopped = [(c, r) for c, r in zip(cases, reviews, strict=True) if blocks(codes_of(r))]
    counts = Counter(code for r in reviews for code in set(codes_of(r)))
    lines = [
        "# LLM hakemi gerçek yanıtlarda (Aşama 7c)",
        "",
        f"- Tarih: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Model: {model}",
        f"- Sohbetler: {source} (kişiler uydurma, yanıtlar botun)",
        f"- Durdurulan yanıt: {len(stopped)}/{len(cases) - len(errors)}",
        f"- Hakem hatası: {len(errors)}/{len(cases)}"
        + (f" (ilk hata: {errors[0].error})" if errors else ""),
        "- Ölçüte göre: " + (", ".join(f"{c} {n}" for c, n in sorted(counts.items())) or "yok"),
        "",
        "Kaçan hatalar burada görünmez; bu liste yalnızca durdurulanların haklı olup olmadığını"
        " okumak içindir.",
        "",
        "## Durdurulan yanıtlar",
        "",
    ]
    for case, result in stopped:
        quotes = "; ".join(f.quote for f in result.findings if f.quote)
        lines += [
            f"- **{case['id']}** {', '.join(codes_of(result))}",
            f"  - Kullanıcı: {' '.join(case['sohbet'][-1][3:].split())}",
            f"  - Bot: {' '.join(case['aday'].split())}",
            f"  - Hakemin alıntısı: {' '.join(quotes.split()) or '-'}",
        ]
    if not stopped:
        lines.append("Yok.")
    return "\n".join([*lines, ""])


def render(
    model: str, cases: list[dict], reviews: list[list[judge.Review]], human: dict[str, bool]
) -> str:
    all_reviews = [r for group in reviews for r in group]
    errors = [r for r in all_reviews if r.error]
    # Uyum ilk okumayla ölçülür; hakemin karar veremediği örnek uyuma katılmaz, ayrıca sayılır.
    scored = [(c, g[0]) for c, g in zip(cases, reviews, strict=True) if not g[0].error]
    decided = [g for g in reviews if not any(r.error for r in g)]
    stable = sum(len({blocks(codes_of(r)) for r in g}) == 1 for g in decided)
    times = sorted(r.duration_ms for r in all_reviews if not r.error)
    lines = [
        "# LLM hakemi ölçümü (Aşama 7c)",
        "",
        f"- Tarih: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Model: {model}",
        f"- Örnek: {len(cases)} (uydurma), her biri {len(reviews[0])} kez okundu",
        f"- Hakem hatası: {len(errors)}/{len(all_reviews)}"
        + (f" (ilk hata: {errors[0].error})" if errors else ""),
        f"- Uydurma alıntı nedeniyle atılan ihlal: {sum(r.discarded for r in all_reviews)}",
        f"- Aynı örnekte aynı karar: {stable}/{len(decided)}",
    ]
    if times:
        lines.append(f"- Süre: ortanca {times[len(times) // 2]} ms, en uzun {times[-1]} ms")
    lines += [
        "",
        "Pozitif = yanıt durdurulmalı.",
        "",
        "| Karşılaştırılan etiket | Örnek | Precision | Recall | Doğruluk | Kappa |"
        " Yanlış alarm | Kaçan |",
        "|---|---|---|---|---|---|---|---|",
    ]
    targets = [("Taslak etiketler", {c["id"]: blocks(c["beklenen"]) for c in cases})]
    if human:
        targets.append(("İnsan etiketleri (kör)", human))
    for name, labels in targets:
        rows = [(labels[c["id"]], blocks(codes_of(r))) for c, r in scored if c["id"] in labels]
        s = agreement([e for e, _ in rows], [p for _, p in rows])
        lines.append(
            f"| {name} | {s['n']} | {number(s['precision'])} | {number(s['recall'])} |"
            f" {number(s['accuracy'])} | {number(s['kappa'])} | {s['fp']} | {s['fn']} |"
        )
    lines += ["", "## Ölçüte göre (taslak etiketler)", "", "| Ölçüt | Beklenen | Bulunan |"]
    lines.append("|---|---|---|")
    for code in sorted({c for case in cases for c in case["beklenen"]}):
        relevant = [r for c, r in scored if code in c["beklenen"]]
        found = sum(code in codes_of(r) for r in relevant)
        lines.append(f"| {code} | {len(relevant)} | {found} |")
    lines += ["", "## Taslak etiketten farklı kararlar", ""]
    different = [(c, r) for c, r in scored if codes_of(r) != sorted(c["beklenen"])]
    for case, result in different:
        quotes = "; ".join(f.quote for f in result.findings if f.quote)
        lines.append(
            f"- **{case['id']}** beklenen {', '.join(case['beklenen']) or 'geçer'}, hakem"
            f" {', '.join(codes_of(result)) or 'geçer'}: {case['aday']}"
            + (f" (hakemin alıntısı: «{quotes}»)" if quotes else "")
        )
    if not different:
        lines.append("Yok.")
    lines += [
        "",
        "> Not: Seti ve hakem istemini aynı kişi (Claude) yazdı; taslak etiketlerle uyum bu yüzden"
        " iyimserdir. Rapora kör insan etiketleriyle ölçülen uyum yazılmalı.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=2, help="her örnek kaç kez okunsun")
    parser.add_argument("--workers", type=int, default=4, help="aynı anda çağrı (kota için 1)")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--sohbetler", nargs="?", type=Path, const=Path(), help="kisi_testi json dosyası"
    )
    args = parser.parse_args()
    if args.repeat < 1 or args.workers < 1:
        parser.error("--repeat ve --workers en az 1 olmalı")

    settings = get_settings()
    llm = get_llm_client(settings.validator_model) if settings.validator_model else get_llm()
    model = f"{llm.provider} / {llm.model}"
    if args.sohbetler is not None:
        source = args.sohbetler
        if source == Path():
            found = sorted(OUTPUT_DIR.glob("kisiler_*.json"))
            if not found:
                sys.exit(f"{OUTPUT_DIR} içinde kisiler_*.json yok; önce kisi_testi çalıştırılmalı.")
            source = found[-1]
        cases = talk_cases(source)
        reviews = run(llm, cases, 1, args.workers)
        report = render_talks(model, source.name, cases, [group[0] for group in reviews])
        save(report, args.out or OUTPUT_DIR / f"hakem_sohbet_{datetime.now():%Y%m%d_%H%M}.md")
        check_answered(reviews)
        return
    cases = load_cases()
    human = json.loads(LABELS_FILE.read_text(encoding="utf-8")) if LABELS_FILE.exists() else {}
    reviews = run(llm, cases, args.repeat, args.workers)
    report = render(model, cases, reviews, human)
    save(report, args.out or OUTPUT_DIR / f"hakem_{datetime.now():%Y%m%d_%H%M}.md")
    check_answered(reviews)


def save(report: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Rapor kaydedildi: {out}")


def check_answered(reviews: list[list[judge.Review]]) -> None:
    if all(r.error for group in reviews for r in group):
        sys.exit("Hakem hiç yanıt vermedi; .env içindeki LLM ayarlarını kontrol edin.")


if __name__ == "__main__":
    main()
