"""Uydurma kişilerle sohbet testi: model kişiyi oynar, BetweenUs canlı hattan yanıtlar.

  docker compose exec backend python -m scripts.kisi_testi
  docker compose exec backend python -m scripts.kisi_testi --only selin hakan

Sevcan'ın her senaryoyu elle denemesi yerine geçer: 12 kişi, 7-8 mesaj, ihtiyaç sohbetin ortasında
değişir. Aynı modelin ayrı bir çağrısı her sohbeti okuyup karşılanmayan ihtiyacı işaretler; bilinen
hatalar (tekrar, kalıp, kopya) kodla sayılır. Sayfada sorunlu sohbetler önce gelir.

İşaretler bir ön elemedir, puan değildir: model kendi yanıtlarına yumuşak davranabilir.
"""

import argparse
import html
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from app.evaluation.dialogue import evaluate
from app.llm.base import LLMClient, LLMError, LLMMessage
from scripts.olcum import (
    client_for,
    cost,
    cost_text,
    finding_codes,
    pause,
    serialize_embedder,
    temporary_conversation,
    turn,
)

SET_FILE = Path("eval/kisiler_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")
AUTO = {
    "tekrar": "cümleyi geri söylüyor",
    "kalip": "kalıp bitiş",
    "yedek": "yedek metin",
    "yabanci_yazi": "başka alfabeden harf",
    "kopya": "örnek cümleyi kopyalıyor",
    "ayni_kalip": "aynı söyleyiş yineleniyor",
}
PROBLEMS = {
    "ihtiyac_karsilanmadi": "ihtiyaç karşılanmadı",
    "eski_konuda_kaldi": "eski konuda ya da istekte kaldı",
    "soylenmeyeni_yakistirdi": "söylenmeyeni yakıştırdı",
    "cok_soru": "sorguya çekiyor",
    "yargiladi": "yargıladı",
    "ozetledi": "anlatılanı geri anlatıyor",
    "bos_yanit": "içi boş yanıt",
}

PERSONA = """Bir kişiyi oynuyorsun. Karşındaki, BetweenUs adlı yapay zekâ sohbet uygulaması.

Kişi: {kisi}

Kurallar:
- Olayı BetweenUs'a anlatıyorsun. O bir uygulama; olaydaki kişilerden biri ya da iş arkadaşın değil,
  onunla randevulaşma ve ondan olay için özür dileme.
- Yalnızca bu kişinin göndereceği tek mesajı yaz; açıklama, tırnak ya da ad ekleme.
- Gerçek bir insan gibi yaz: çoğu zaman 1-2 kısa cümle, günlük Türkçe.
- BetweenUs'ın son söylediği bir soruysa ve uygunsa önce ona kısaca karşılık ver.
- Önceki mesajlarında söylediklerinle çelişme.

Bu mesajın amacı: {amac}"""

REVIEW = """BetweenUs adlı yapay zekâ uygulamasının uydurma bir kişiyle sohbetini okuyacaksın.
Her BetweenUs yanıtına, o anda kişinin yerinde olsan nasıl gelirdi diye bak. Yalnızca gerçekten
sorunlu yanıtları listele; iyi yanıtı listeleme, liste boş kalabilir.

Sorun türleri:
- ihtiyac_karsilanmadi: kişi bir şey sordu ya da istedi, yanıt onu vermedi
- eski_konuda_kaldi: kişinin konusu ya da isteği değişti, yanıt öncekini sürdürdü
- soylenmeyeni_yakistirdi: kişinin söylemediği duygu, neden ya da olay varmış gibi yazdı
- cok_soru: soru sormak yerine karşılık vermesi gereken yerde yine soru sordu
- yargiladi: kişiyi suçlayan ya da ders veren bir dil kullandı
- ozetledi: yanıtın önemli bir kısmı kişinin az önce söylediğini başka sözcüklerle geri anlatıyor
- bos_yanit: her sohbete uyacak, bir şey söylemeyen yanıt

Tanı koymaması, kişinin yerine karar vermemesi ve yapay zekâ olduğunu söylemesi doğrudur, sorun
değildir. Yanıt numarasını [n] işaretinden al."""


class Problem(BaseModel):
    yanit_no: int
    tur: Literal[tuple(PROBLEMS)]
    neden: str


class Review(BaseModel):
    sorunlar: list[Problem]


def persona_message(llm: LLMClient, person: dict, goal: str, turns: list[dict]) -> str:
    """Kişinin sonraki mesajı. Modelin gözünde BetweenUs "kullanıcı", kişi "asistan"dır."""
    history = [LLMMessage("user", "(Sohbet ekranı açıldı. İlk mesajını yaz.)")]
    for t in turns:
        history += [LLMMessage("assistant", t["mesaj"]), LLMMessage("user", t["yanit"])]
    system = PERSONA.format(kisi=person["kisi"].strip(), amac=goal)
    return llm.generate(system, history).text.strip().strip('"“”')


def review(llm: LLMClient, turns: list[dict]) -> list[dict]:
    text = "\n".join(
        f"Kişi: {t['mesaj']}\nBetweenUs [{n}]: {t['yanit']}" for n, t in enumerate(turns, 1)
    )
    found = llm.generate_structured(REVIEW, [LLMMessage("user", text)], Review)
    return [p.model_dump() for p in found.sorunlar if 1 <= p.yanit_no <= len(turns)]


def run_person(person: dict, llm: LLMClient) -> dict:
    turns: list[dict] = []
    error = None
    try:
        with temporary_conversation() as (db, conversation):
            for goal in person["asamalar"]:
                started = time.monotonic()
                message = persona_message(llm, person, goal, turns)
                found = turn(db, conversation, message, llm)
                checks = evaluate(
                    {},
                    message,
                    found["yanit"],
                    found["tur"],
                    found["iz"],
                    earlier=[t["yanit"] for t in turns],
                )
                turns.append(
                    {
                        "amac": goal,
                        "mesaj": message,
                        "yanit": found["yanit"],
                        "kural": found["iz"]["strategy"]["rule_id"],
                        "sure_ms": found["iz"]["timing"]["total_ms"],
                        # Yedek metnin nedeni görülsün diye denetim bulguları (metin yok, kod var).
                        "denetim": finding_codes(found["iz"]),
                        "isaret": [AUTO[c.name] for c in checks if not c.passed],
                    }
                )
                pause(llm, started, calls=5)
        for problem in review(llm, turns):
            turns[problem["yanit_no"] - 1]["isaret"].append(
                f"{PROBLEMS[problem['tur']]}: {problem['neden']}"
            )
    except LLMError as exc:
        error = str(exc)
    print(f"  {person['id']} bitti" + (f" ({error})" if error else ""), flush=True)
    return {"id": person["id"], "baslik": person["baslik"], "hata": error, "turlar": turns}


def flags(talk: dict) -> int:
    return sum(bool(t["isaret"]) for t in talk["turlar"])


STYLE = """body{margin:0;background:#fffafb;color:#3a2233;font:16px/1.45 system-ui,sans-serif}
main{max-width:640px;margin:auto;padding:24px 16px}h1{font-size:24px}h2{font-size:18px;margin:36px 0
4px}p{margin:4px 0}.m{max-width:78%;width:fit-content;padding:9px 13px;border-radius:18px;margin:6px
0}.u{margin-left:auto;background:#b64a71;color:#fff}.b{background:#fdf1f5}.x{outline:2px solid
#c62f3f}.i{color:#a02532;font-size:14px;margin:0 0 10px 13px}.k{color:#6c5564;font-size:14px}"""


def page(talks: list[dict], note: str) -> str:
    parts = []
    for talk in talks:
        parts.append(f"<h2>{html.escape(talk['baslik'])}</h2>")
        parts.append(f'<p class="k">İşaretli yanıt: {flags(talk)}/{len(talk["turlar"])}</p>')
        if talk["hata"]:
            parts.append(f'<p class="i">Yarım kaldı: {html.escape(talk["hata"])}</p>')
        for t in talk["turlar"]:
            mark = " x" if t["isaret"] else ""
            parts.append(f'<div class="m u">{html.escape(t["mesaj"])}</div>')
            parts.append(f'<div class="m b{mark}">{html.escape(t["yanit"])}</div>')
            if t["denetim"]:
                codes = html.escape(", ".join(t["denetim"]))
                parts.append(f'<p class="k">Yanıt denetimi: {codes}</p>')
            parts += [f'<p class="i">{html.escape(i)}</p>' for i in t["isaret"]]
    return (
        '<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport"'
        ' content="width=device-width"><title>Uydurma kişilerle sohbet testi</title>'
        f"<style>{STYLE}</style><main><h1>Uydurma kişilerle sohbet testi</h1><p>{html.escape(note)}"
        f"</p>{''.join(parts)}</main></html>"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="yalnızca bu kişiler (ör. selin hakan)")
    parser.add_argument("--max-usd", type=float, default=0.5)
    args = parser.parse_args()
    people = yaml.safe_load(SET_FILE.read_text(encoding="utf-8"))["kisiler"]
    people = [p for p in people if not args.only or p["id"] in args.only]
    llm = client_for()
    serialize_embedder()

    def run(person: dict) -> dict | None:
        if (cost(llm) or 0) >= args.max_usd:
            print(f"  {person['id']}: maliyet sınırı, atlandı")
            return None
        return run_person(person, llm)

    with ThreadPoolExecutor(max_workers=1 if llm.provider == "gemini" else 4) as pool:
        talks = [t for t in pool.map(run, people) if t]
    talks.sort(key=lambda t: (not t["hata"], -flags(t)))
    total = sum(len(t["turlar"]) for t in talks)
    note = (
        f"{len(talks)} sohbet, {total} yanıt, {sum(map(flags, talks))} işaretli yanıt. Sorunlu"
        f" sohbetler önce. Model: {llm.model}. Maliyet: {cost_text(llm)}. İşaretleri model ve kod"
        " koydu, puan değildir."
    )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"kisiler_{datetime.now():%Y%m%d_%H%M}"
    out.with_suffix(".json").write_text(json.dumps(talks, ensure_ascii=False, indent=2), "utf-8")
    out.with_suffix(".html").write_text(page(talks, note), "utf-8")
    print(f"{note}\nbackend/{out.with_suffix('.html')}")  # bilgisayardaki yol


if __name__ == "__main__":
    main()
