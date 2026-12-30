"""Yaşanmış bir sohbetteki kusurun hangi talimattan geldiğini arar. GEÇİCİ dosya (2026-12-30).

Kullanım (Docker):
  docker compose exec backend python -m scripts.neden_deneyi --ara "sohbette geçen bir sözcük"

Sözcüğün geçtiği en yeni sohbet yerel veritabanından okunur. Kayıtlı analiz sonuçlarıyla her
yanıtın talimatı aynı kod yolundan yeniden kurulur; kural ve bilgi tabanı parçaları kayıtla
karşılaştırılır. Sonra aynı yanıt, talimatın parçaları tek tek çıkarılarak gerçek modele yeniden
yazdırılır. Geçmiş hep yaşanan sohbetin geçmişidir; böylece bir yanıttaki fark sonrakine taşmaz.

Risk ve analiz yeniden çalışmaz, yanıt denetimi uygulanmaz. Geçici kayıtlar sonda silinir. Rapor
eval/sonuclar/neden_<tarih-saat>.html ve .json; ikisinde de sohbetin metni bulunur ve git'e girmez.
"""

import argparse
import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape
from typing import get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.analyzer import MessageAnalysis
from app.chat.models import Conversation, Message
from app.core.db import get_session_factory
from app.evaluation.echo import is_echo
from app.llm.base import LLMClient, LLMError, LLMMessage, LLMResult
from app.llm.factory import get_llm
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.safety.risk.classifier import RiskAssessment, Signal
from app.safety.risk.lexicon import normalize
from app.safety.validator.rules import question_count, sentences
from app.users.models import Profile, User
from scripts.eval_dialogue import OUTPUT_DIR, STYLE, cost

# Parça adı -> talimattaki başlığın başı.
SECTIONS = {
    "strateji": "## Bu yanıt için strateji",
    "bilgi": "## Bilgi tabanından",
    "soru notu": "## Bu yanıt için tarz",
    "duygu notu": "## Duygu yansıtma",
    "örnekler": "## Örnek yanıtlar",
    "profil": "## Kullanıcının kayıt formunda",
    "yaklaşım": "## Yaklaşımın",
}
# "Yaklaşımın" bölümünde yorum yapmayı sınırlayan maddelerin başları.
CAUTION = (
    "- Gözlem ve yorumlarını kesin",
    "- Kesin yargı, ihtiyatlı yorum",
    "- Kullanıcının önceki bir mesajındaki",
    "- Kullanıcının söylemediği bir kişiyi",
    "- Varsayım yapmadan önce",
)
MIN_WORDS = 4  # "merhaba" gibi mesajların yanıtı bir şey göstermez
VARIANTS: dict[str, set[str]] = {
    "Bugünkü hâl": set(),
    "Strateji şablonu yok": {"strateji"},
    "Bilgi tabanı yok": {"bilgi"},
    "Soru notu yok": {"soru notu"},
    "Duygu notu yok": {"duygu notu"},
    "İhtiyat maddeleri yok": {"ihtiyat"},
    "İhtiyat maddeleri ve strateji yok": {"ihtiyat", "strateji"},
    "BDT adımı açık": {"adım", "strateji", "bilgi"},
    "BDT adımı açık, ihtiyat maddeleri yok": {"adım", "strateji", "bilgi", "ihtiyat"},
    "Örnekler yok": {"örnekler"},
    "Profil yok": {"profil"},
    "Yalnızca sınırlar ve örnekler": set(SECTIONS) - {"örnekler"},
    "Yalnızca sınırlar": set(SECTIONS),
}
# Hazırlanan BDT adımlarının metni (henüz bu dalda değil). İlk mesajda olay konuşulur, ikincide
# düşünce sorulur, sonra düşünceye bakılır; adım sırası burada varsayımdır, analizden gelmez.
LISTEN = "Anlattığına kısa ve doğal bir karşılık ver; anlattığı olayı merak et."
THOUGHT = (
    "Olay anlaşıldı. Şimdi o an aklından ne geçtiğini ya da ne hissettiğini merak et; düşünceyi"
    " onun yerine sen yazma."
)
EXAMINE = (
    "Kullanıcı düşüncesini söyledi. Doğru ya da yanlış deme; o düşünceye özel ve henüz sormadığın"
    " tek bir soruyla başka bir açıyı merak et."
)
FAULTS = {
    "geri okuma": None,
    "erteleme": r"\b(simdilik|biraz zaman|zaman gec\w*|zorunda degilsin|sonra bak\w*)",
    "niyetini bilemeyiz": r"\b(niyet\w*|emin ol\w*|kesin)\b.{0,40}\b(bilem\w+|bilinem\w+|olam\w+)",
    "istersen / dinliyorum": r"\bistersen\b|\bdinliyorum\b|\banlatmaya devam",
}


class ReplayLLM(LLMClient):
    """Kayıtlı sonuçları döndürür, yanıt için kurulan talimatı saklar."""

    provider, model = "tekrar", "tekrar"

    def __init__(self) -> None:
        self.trace: dict = {}
        self.reply = ""
        self.prompt: tuple[str, list[LLMMessage]] | None = None

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        self.prompt = (system, list(messages))
        return LLMResult(text=self.reply, model=self.model, latency_ms=0)

    def generate_structured(self, system, messages, schema):
        if schema is RiskAssessment:
            risk = self.trace["risk"]
            stored = {k: v for k, v in (risk.get("assessment") or {}).items() if v is not None}
            known = {k: v for k, v in stored.items() if k in schema.model_fields}
            base = {
                "level": risk.get("llm_level") or "low",
                "signals": [x for x in risk["signals"] if x in get_args(Signal)][:5],
                "rationale": "",
            }
            return schema.model_validate(base | known)
        if schema is MessageAnalysis:
            fields = {k: v for k, v in self.trace["analysis"].items() if k in schema.model_fields}
            return schema.model_validate(fields | {"gerekce": ""})
        raise LLMError("Bu adımın sonucu kayıtta yok.")


def find_conversation(db: Session, word: str) -> Conversation | None:
    return db.scalar(
        select(Conversation)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(Message.role == "user", Message.content.ilike(f"%{word}%"))
        .order_by(Message.created_at.desc())
        .limit(1)
    )


def rebuild(db: Session, original: Conversation) -> list[dict]:
    """Her LLM yanıtı için o anki talimat ve geçmiş."""
    rows = db.execute(
        select(Message, PipelineTrace.data)
        .outerjoin(PipelineTrace, PipelineTrace.message_id == Message.id)
        .where(Message.conversation_id == original.id)
        .order_by(Message.created_at)
    ).all()
    user = User(nickname=f"neden_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.flush()
    profile = db.get(Profile, original.user_id)
    if profile:
        columns = {c.key: getattr(profile, c.key) for c in Profile.__table__.columns}
        db.add(Profile(**columns | {"user_id": user.id}))
    copy = Conversation(user_id=user.id)
    db.add(copy)
    db.commit()
    llm, turns = ReplayLLM(), []
    try:
        for index, (message, _) in enumerate(rows):
            if message.role == "assistant" and (index == 0 or rows[index - 1][0].role != "user"):
                # Karşılama gibi, kullanıcı mesajına yanıt olmayan metin.
                db.add(Message(conversation_id=copy.id, role="assistant", content=message.content))
                db.commit()
                continue
            if message.role != "user" or index + 1 == len(rows):
                continue
            answer, trace = rows[index + 1]
            if not trace:
                continue
            llm.trace, llm.reply, llm.prompt = trace, answer.content, None
            made = handle_message(db, copy, message.content, llm).assistant_message
            now = db.scalar(select(PipelineTrace.data).where(PipelineTrace.message_id == made.id))
            if llm.prompt is None:
                continue

            def key(data: dict) -> tuple:
                found = (data.get("rag") or {}).get("documents") or []
                rule = (data.get("strategy") or {}).get("rule_id")
                return rule, [(d["id"], d["heading"]) for d in found]

            turns.append(
                {
                    "mesaj": message.content,
                    "canli": answer.content,
                    "kural": key(trace)[0],
                    "ayni": key(trace) == key(now),
                    "talimat": llm.prompt[0],
                    "gecmis": llm.prompt[1],
                }
            )
    finally:
        db.rollback()
        db.delete(user)
        db.commit()
    return turns


def without(system: str, removed: set[str]) -> str:
    """Talimattan adı verilen parçaları çıkarır."""
    parts = re.split(r"(?m)^(?=## )", system)
    heads = tuple(SECTIONS[name] for name in removed if name in SECTIONS)
    text = "".join(p for p in parts if not (heads and p.startswith(heads)))
    if "ihtiyat" in removed:
        text = "\n".join(x for x in text.split("\n") if not x.startswith(CAUTION))
    return text.strip()


def variant_prompt(system: str, removed: set[str], index: int) -> str:
    text = without(system, removed)
    if "adım" not in removed:
        return text
    step = (LISTEN, THOUGHT)[index] if index < 2 else EXAMINE
    return f"{text}\n\n## Bu yanıt için merak ettiğin\n\n{step}"


def faults(user_text: str, reply: str) -> set[str]:
    text = normalize(reply)
    found = {name for name, pattern in FAULTS.items() if pattern and re.search(pattern, text)}
    if is_echo(user_text, next(iter(sentences(reply)), "")):
        found.add("geri okuma")
    return found


def table(turns: list[dict], results: dict) -> str:
    names = [*FAULTS, "soru"]
    head = "".join(f"<th>{escape(n)}</th>" for n in names)
    out = [f"<table><tr><th></th>{head}</tr>"]
    for variant in VARIANTS:
        replies = [(t["mesaj"], r) for i, t in enumerate(turns) for r in results[variant][i]]
        marks = [faults(m, r) for m, r in replies]
        counts = [sum(n in m for m in marks) for n in FAULTS]
        counts.append(sum(question_count(r) > 0 for _, r in replies))
        cells = "".join(f"<td>{c}/{len(replies)}</td>" for c in counts)
        out.append(f"<tr><td>{escape(variant)}</td>{cells}</tr>")
    return "\n".join([*out, "</table>"])


def report(turns: list[dict], results: dict, note: str) -> str:
    out = [
        '<!doctype html><html lang="tr"><meta charset="utf-8"><title>Neden deneyi</title>',
        f"<style>{STYLE}</style><h1>Hangi talimat ne yapıyor?</h1><p>{escape(note)}</p>",
        "<p>Her satır aynı sohbetin aynı yanıtlarıdır; yalnızca adı yazan parça değişti.</p>",
        table(turns, results),
    ]
    for i, turn in enumerate(turns):
        out.append(f'<h2>{i + 1}. yanıt</h2><div class="user">{escape(turn["mesaj"])}</div>')
        out.append(f"<p><b>Canlıda giden:</b> {escape(turn['canli'])}</p>")
        for variant in VARIANTS:
            items = "".join(f"<li>{escape(r)}</li>" for r in results[variant][i])
            out.append(f"<h3>{escape(variant)}</h3><ul>{items}</ul>")
        out.append(
            f"<details><summary>Modele giden talimat</summary><div class='text'>"
            f"{escape(turn['talimat'])}</div></details>"
        )
    return "\n".join([*out, "</html>"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ara", required=True, help="sohbette geçen bir sözcük")
    parser.add_argument("--tekrar", type=int, default=4, help="her hâl için yanıt sayısı")
    parser.add_argument("--max-usd", type=float, default=0.5)
    args = parser.parse_args()
    with get_session_factory()() as db:
        original = find_conversation(db, args.ara)
        if original is None:
            raise SystemExit("Bu sözcüğün geçtiği bir sohbet bulunamadı.")
        turns = [t for t in rebuild(db, original) if len(t["mesaj"].split()) >= MIN_WORDS]
    if not turns:
        raise SystemExit("Bu sohbette modelin yazdığı bir yanıt yok.")
    same = sum(t["ayni"] for t in turns)
    print(f"{len(turns)} yanıtın talimatı kuruldu; {same} tanesi kayıtla aynı kural ve notlarda.")

    llm = get_llm()

    def write(job: tuple[str, int]) -> str:
        variant, index = job
        if (cost(llm) or 0) >= args.max_usd:
            return "(maliyet sınırı: çalıştırılmadı)"
        turn = turns[index]
        try:
            system = variant_prompt(turn["talimat"], VARIANTS[variant], index)
            return llm.generate(system, turn["gecmis"]).text
        except LLMError as exc:
            return f"(yanıt alınamadı: {exc})"

    jobs = [(v, i) for v in VARIANTS for i in range(len(turns)) for _ in range(args.tekrar)]
    print(f"{len(jobs)} yanıt yazdırılıyor; birkaç dakika sürebilir...", flush=True)
    results = {v: [[] for _ in turns] for v in VARIANTS}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (variant, index), text in zip(jobs, pool.map(write, jobs), strict=True):
            results[variant][index].append(text)

    total = cost(llm)
    price = f"{total:.3f} dolar" if total is not None else "bilinmiyor"
    note = f"{llm.provider} / {llm.model}; {same}/{len(turns)} talimat kayıtla aynı; {price}"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"neden_{datetime.now():%Y%m%d_%H%M}.html"
    out.write_text(report(turns, results, note), encoding="utf-8")
    raw = {
        "not": note,
        "yanitlar": results,
        "turlar": [{k: t[k] for k in ("mesaj", "canli", "kural", "ayni")} for t in turns],
    }
    out.with_suffix(".json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(note)
    print(f"\nRapor kaydedildi: backend/{out}")


if __name__ == "__main__":
    main()
