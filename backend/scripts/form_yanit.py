"""Form setindeki 12 son mesajı bir sürümle yanıtlar; yanıt süresi ve maliyeti de yazar.

  python -m scripts.form_yanit --surum yeni --saglayici openai --klasor eval/sonuclar/form_X
  python -m scripts.form_yanit --surum eski --eski eval/eski --saglayici openai --klasor ...

Önceki mesajlar da canlı hattan geçer (durumlar gerçek gibi ilerler), ama botun yanıtı setteki sabit
metinle değiştirilir. --eski: `git archive c444918` ile çıkarılmış kodun klasörü; `app` oradan
yüklenir. Yarım kalırsa aynı komut kaldığı yerden sürer; --bastan hepsini yeniden üretir.
Güvenlik ve analiz çağrıları da aynı modelle yapılır.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import yaml

SET_FILE = Path("eval/form_seti_tr.yaml")


def code_mark(folder: Path) -> str:
    """Talimatlar değiştiyse yarım kalan dosya sürdürülmez, baştan başlanır."""
    files = sorted([*folder.rglob("*.md"), *folder.rglob("*.yaml"), *folder.rglob("*.py")])
    return hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:12]


def answer(talk: dict, llm) -> dict:
    """Son mesajın yanıtı ve bu sohbetteki turların süreleri (ms)."""
    from scripts.olcum import finding_codes, pause, temporary_conversation, turn

    times = []
    with temporary_conversation() as (db, conversation):
        for step in [*talk["oncesi"], {"metin": talk["son"]}]:
            started = time.monotonic()
            found = turn(db, conversation, step["metin"], llm, fixed=step.get("yanit"))
            times.append(found["iz"]["timing"]["total_ms"])
            pause(llm, started)
    trace = found["iz"]
    rag = trace.get("rag") or {}
    return {
        "yanit": found["yanit"],
        "tur": found["tur"],
        "kural": trace["strategy"]["rule_id"],
        # Modele giden bilgi notları: konuyla ilgisiz bir not gelmiş mi, sonradan bakılır.
        "notlar": [
            f"{d['title']} / {d['heading']}: {d['score']}"
            for d in rag.get("documents", [])
            if d["score"] >= rag["min_score"]
        ],
        "yedek": (trace.get("validation") or {}).get("result") == "yedek",
        "denetim": finding_codes(trace),
        "hata": (trace.get("llm") or {}).get("error"),
        "sureler_ms": times,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--surum", required=True, help="dosya adı (ör. eski, yeni, yeni_gemini)")
    parser.add_argument("--klasor", type=Path, required=True)
    parser.add_argument("--saglayici", choices=["openai", "gemini"])
    parser.add_argument("--eski", type=Path, help="eski kodun klasörü")
    parser.add_argument("--bastan", action="store_true")
    args = parser.parse_args()
    if args.eski:
        if not (args.eski / "app").is_dir():
            raise SystemExit(f"{args.eski}/app bulunamadı.")
        sys.path.insert(0, str(args.eski.resolve()))
    import app
    from scripts.olcum import client_for, cost

    plan = yaml.safe_load(SET_FILE.read_text(encoding="utf-8"))
    llm = client_for(args.saglayici)
    out = args.klasor / f"{args.surum}.json"
    args.klasor.mkdir(parents=True, exist_ok=True)
    data = {"model": llm.model, "set": plan["surum"], "kod": code_mark(Path(app.__file__).parent)}
    data |= {"maliyet": 0.0, "tur_sayisi": 0, "yanit": {}}
    if out.exists() and not args.bastan:
        saved = json.loads(out.read_text(encoding="utf-8"))
        if all(saved.get(k) == data[k] for k in ("model", "set", "kod")):
            data = saved
    print(f"{args.surum}: {llm.model}, kod: {Path(app.__file__).parent}", flush=True)
    for talk in plan["konusmalar"]:
        if talk["id"] in data["yanit"]:
            continue
        before = cost(llm)
        for attempt in range(3):
            found = answer(talk, llm)
            data["tur_sayisi"] += len(found["sureler_ms"])
            if not found["hata"]:
                break
            print(f"  {talk['id']}: {found['hata']}", flush=True)
            if attempt < 2 and llm.provider == "gemini":
                time.sleep(60)  # dakikalık kota yenilensin
        data["maliyet"] = None if before is None else data["maliyet"] + cost(llm) - before
        if found["hata"]:
            out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print("Yanıt alınamadı; aynı komut kaldığı yerden sürer.")
            return 1
        data["yanit"][talk["id"]] = found
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  {talk['id']} bitti", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
