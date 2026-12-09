"""İki deney raporunu (run_experiments çıktısı) tur tur karşılaştırır.

Kullanım (Docker):
  docker compose exec backend python -m scripts.compare_experiments \\
      eval/sonuclar/deney_20261209_1816.md eval/sonuclar/deney_<yeni>.md

Her tur için eski ve yeni raporda: analizin ham söylenen / tahmin edilen duygular, kök
denetiminin (E1) bunlara yaptığı düzeltme, otomatik düşünce, olası
mekanizmalar, doğrulama ve ret alanları, strateji ve kural, hipotez durumları, getirilen
dokümanlar, yanıt ve yanıttaki kesin dil / ihtiyatlı ifade işaretleri yan yana yazılır.
Sonuç ekrana basılır ve eval/sonuclar/karsilastirma_<tarih-saat>.md dosyasına kaydedilir.
Raporlar değiştirilmez.

Beklentilerin karşılanıp karşılanmadığına insan karar verir; betik yalnızca farkları görünür kılar.
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from app.evaluation.language import assertive_phrases, tentative_phrases


def parse(path: Path) -> dict[str, dict]:
    """Rapordaki her "### <tur>" bölümünden alanları çıkarır."""
    turns: dict[str, dict] = {}
    for block in path.read_text(encoding="utf-8").split("\n### ")[1:]:
        title, _, body = block.partition("\n")
        analysis_match = re.search(r"```json\n(.*?)\n```", body, re.S)
        try:
            analysis = json.loads(analysis_match.group(1)) if analysis_match else {}
        except json.JSONDecodeError:
            analysis = {}
        strategy = re.search(r"- Strateji: (\S+) \(kural (\S+)\)", body)
        hyp_match = re.search(r"- Hipotezler: (\{.*\})", body)
        reply = "\n".join(
            line[2:] for line in body.splitlines() if line.startswith("> ") or line == ">"
        ).strip()
        docs = re.search(r"\*\*4\. Bilgi tabanından gelen dokümanlar:\*\* (.*)", body)
        guard = re.search(r"- Duygu denetimi \(E1[^:]*: (.*)", body)
        turns[title.strip()] = {
            "analysis": analysis,
            "strategy": strategy.group(1) if strategy else "?",
            "rule": strategy.group(2) if strategy else "?",
            "hypotheses": json.loads(hyp_match.group(1)) if hyp_match else {},
            "reply": reply,
            "docs": docs.group(1) if docs else "",
            "guard": guard.group(1) if guard else "—",
        }
    return turns


def statuses(hyp: dict) -> str:
    active = hyp.get("active", [])
    parts = [
        f"{h['mechanism']}={h['status']}" + (f" ({h['basis']})" if h.get("basis") else "")
        for h in active
    ]
    for key, label in (("rejected", "reddedildi"), ("confirmed", "doğrulandı")):
        if hyp.get(key):
            parts.append(f"bu turda {label}: {', '.join(hyp[key])}")
    return "; ".join(parts) or "yok"


def field(analysis: dict, name: str) -> str:
    value = analysis.get(name)
    if value is None or value == [] or value == "":
        return "—"
    return ", ".join(value) if isinstance(value, list) else str(value)


ROWS = [
    ("Söylenen duygular", lambda t: field(t["analysis"], "duygular")),
    ("Tahmin edilen duygular", lambda t: field(t["analysis"], "olasi_duygular")),
    ("Duygu denetimi (E1)", lambda t: t["guard"]),
    ("Otomatik düşünce", lambda t: field(t["analysis"], "otomatik_dusunce")),
    ("Olası mekanizmalar", lambda t: field(t["analysis"], "olasi_mekanizmalar")),
    ("Davranış beyanı", lambda t: field(t["analysis"], "davranis_beyani")),
    ("Sorulan hipoteze cevap", lambda t: field(t["analysis"], "sorulan_hipotez_cevabi")),
    (
        "Doğrulanan (eski alan) / reddedilen",
        lambda t: f"{field(t['analysis'], 'dogrulanan_hipotezler')} / "
        f"{field(t['analysis'], 'reddedilen_hipotezler')}",
    ),
    ("Dinleme tercihi", lambda t: field(t["analysis"], "dinleme_tercihi")),
    ("Strateji (kural)", lambda t: f"{t['strategy']} ({t['rule']})"),
    ("Hipotez durumları", lambda t: statuses(t["hypotheses"])),
    ("Getirilen dokümanlar", lambda t: t["docs"]),
    ("Kesin dil işaretleri", lambda t: ", ".join(assertive_phrases(t["reply"])) or "yok"),
    ("İhtiyatlı ifadeler", lambda t: ", ".join(tentative_phrases(t["reply"])) or "yok"),
]


def cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def compare(old: dict, new: dict, old_name: str, new_name: str) -> str:
    lines = [
        "# Deney karşılaştırması",
        "",
        f"- Eski: `{old_name}`",
        f"- Yeni: `{new_name}`",
        f"- Tarih: {datetime.now().isoformat(timespec='minutes')}",
        "",
    ]
    for title in list(dict.fromkeys([*old, *new])):
        o, n = old.get(title), new.get(title)
        lines += [f"## {title}", "", "| Alan | Eski | Yeni |", "| --- | --- | --- |"]
        for name, get in ROWS:
            ov = get(o) if o else "(yok)"
            nv = get(n) if n else "(yok)"
            mark = "" if ov == nv else " **≠**"
            lines.append(f"| {name}{mark} | {cell(ov)} | {cell(nv)} |")
        lines += [
            "",
            "**Eski yanıt:** " + (cell(o["reply"]) if o else "(yok)"),
            "",
            "**Yeni yanıt:** " + (cell(n["reply"]) if n else "(yok)"),
            "",
        ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    report = compare(parse(args.old), parse(args.new), args.old.name, args.new.name)
    print(report)
    out = args.out or args.new.parent / f"karsilastirma_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text(report, encoding="utf-8")
    print(f"\nKarşılaştırma kaydedildi: {out}")


if __name__ == "__main__":
    main()
