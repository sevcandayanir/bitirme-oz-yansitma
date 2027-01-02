"""Google Form puanlarını sürümlere göre özetler; maliyet ve yanıt süresini yanına koyar.

  python -m scripts.form_sonuc eval/sonuclar/form_X

Formdan indirilen .csv ya da .zip dosyası bu klasöre konur (en yenisi okunur). Sonuç ekrana ve
sonuc.md dosyasına yazılır. Rumuzlar dışında kişisel bilgi okunmaz.
"""

import argparse
import csv
import io
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

NAMES = {
    "eski": "Önceki sürüm (ChatGPT)",
    "yeni": "Yeni sürüm (ChatGPT)",
    "yeni_gemini": "Yeni sürüm (Gemini)",
}
COLUMN = re.compile(r"^(\d+[ABC])\.")


def read_rows(folder: Path) -> list[dict[str, str]]:
    files = [f for f in folder.iterdir() if f.suffix.lower() in (".csv", ".zip")]
    if not files:
        raise SystemExit(f"{folder} klasöründe .csv ya da .zip dosyası yok.")
    newest = max(files, key=lambda f: f.stat().st_mtime)
    raw = newest.read_bytes()
    if newest.suffix.lower() == ".zip":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            raw = archive.read(next(n for n in archive.namelist() if n.lower().endswith(".csv")))
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def scores(rows: list[dict[str, str]], key: dict) -> list[dict]:
    """Her puan: kim, sürüm, konu, puan."""
    found = []
    for number, row in enumerate(rows, 1):
        rater = (row.get("Rumuz") or "").strip() or f"{number}. kişi"
        for column, value in row.items():
            match = COLUMN.match(column or "")
            if match and (value or "").strip():
                score = int(float(value))
                if not 1 <= score <= 5:
                    raise ValueError(f"{column[:4]}: puan 1-5 arasında değil ({value})")
                # Aynı rumuz iki kez kullanılmış olabilir; yanıtlar karışmaz.
                entry = {"kim": (number, rater), "puan": score, **key[match[1]]}
                found.append(entry)
    if not found:
        raise SystemExit("Dosyada puan sütunu bulunamadı.")
    return found


def table(found: list[dict], field: str, title: str) -> list[str]:
    groups = defaultdict(lambda: defaultdict(list))
    for s in found:
        name = s[field][1] if field == "kim" else s[field]
        groups[(s[field], name)][s["surum"]].append(s["puan"])
    lines = [f"| {title} | {' | '.join(NAMES.values())} |", "| --- | --- | --- | --- |"]
    for (_, name), by_version in groups.items():
        cells = [f"{mean(by_version[v]):.2f}" if by_version[v] else "-" for v in NAMES]
        lines.append(f"| {name.replace('|', '/')} | {' | '.join(cells)} |")
    return lines


def report(found: list[dict], runs: dict[str, dict]) -> str:
    raters = len({s["kim"] for s in found})
    lines = [
        "# Form sonucu",
        "",
        f"{raters} kişi, {len(found)} puan. Ölçek 1-5; önceki 0-2 puanlarıyla karşılaştırılamaz.",
        "",
        "| Sürüm | Ortalama | 4-5 alan | 1-2 alan | Yanıt süresi (ortanca) | Mesaj maliyeti |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for version, name in NAMES.items():
        points = [s["puan"] for s in found if s["surum"] == version]
        run = runs[version]
        times = [ms for r in run["yanit"].values() for ms in r["sureler_ms"]]
        price = run["maliyet"]
        lines.append(
            f"| {name}, {run['model']} | {mean(points):.2f} | {sum(p >= 4 for p in points)}"
            f"/{len(points)} | {sum(p <= 2 for p in points)}/{len(points)}"
            f" | {median(times) / 1000:.1f} sn"
            f" | {'-' if price is None else f'{price / run["tur_sayisi"]:.5f} dolar'} |"
        )
    lines += [
        "",
        "Süre, risk ve analiz dahil bütün turu kapsar. Gemini'nin maliyeti ücretli katmandaki"
        " karşılığıdır; ücretsiz katmanda ödeme yoktur.",
        "",
        "## Puanlayan",
        "",
        *table(found, "kim", "Puanlayan"),
        "",
        "## Konu",
        "",
        *table(found, "konu", "Konu"),
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("klasor", type=Path)
    folder = parser.parse_args().klasor

    def load(name: str) -> dict:
        return json.loads((folder / name).read_text(encoding="utf-8"))

    found = scores(read_rows(folder), load("anahtar_ACMA.json"))
    text = report(found, {v: load(f"{v}.json") for v in NAMES})
    (folder / "sonuc.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
