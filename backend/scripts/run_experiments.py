"""Gerçek LLM ile deney konuşmalarını çalıştırır ve her turu raporlar.

Kullanım (Docker):
  docker compose exec backend python -m scripts.run_experiments

Her tur için şunlar yazılır: analiz JSON'u (gerekçe dahil), risk, seçilen strateji ile kural,
kanıtlar ve uygunluk kontrolü, hipotezler, eklenen talimatlar, bilgi tabanından gelen dokümanlar
ve LLM'in kullanıcıya verdiği yanıt. Rapor ekrana basılır ve
eval/sonuclar/deney_<tarih-saat>.md dosyasına kaydedilir.

Deney için geçici bir kullanıcı açılır ve sonunda (konuşmaları, hipotezleri ve izleriyle birlikte)
silinir. Cümleler sentetiktir (eval/deneyler_tr.yaml). Ücretsiz kotanın dakika sınırı için
mesajlar arasında --delay saniye beklenir.
"""

import argparse
import json
import time
import uuid
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel
from sqlalchemy import select

from app.analysis.analyzer import MessageAnalysis
from app.chat.models import Conversation
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.evaluation.language import assertive_phrases, tentative_phrases
from app.llm.base import LLMClient, LLMMessage, LLMResult
from app.llm.factory import get_llm
from app.orchestrator.models import PipelineTrace
from app.orchestrator.pipeline import handle_message
from app.users.models import User

DEFAULT_FILE = Path("eval/deneyler_tr.yaml")
OUTPUT_DIR = Path("eval/sonuclar")


class RecordingLLM(LLMClient):
    """Gerçek LLM'i sarar ve analiz çıktısının tamamını (gerekçe dahil) kaydeder."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.model = getattr(inner, "model", "?")
        self.last_analysis: MessageAnalysis | None = None

    def generate(self, system: str, messages: list[LLMMessage]) -> LLMResult:
        return self.inner.generate(system, messages)

    def generate_structured(self, system, messages, schema: type[BaseModel]):
        result = self.inner.generate_structured(system, messages, schema)
        if schema is MessageAnalysis:
            self.last_analysis = result
        return result


def guard_note(guard: dict | None) -> str:
    """Kök denetiminin analize yaptığı düzeltme (tahmine taşınan ya da olumsuz kullanıldığı
    için çıkarılan duygular)."""
    if not guard or not (guard.get("moved_to_guess") or guard.get("dropped_negated")):
        return "değişiklik yok"
    parts = []
    if guard.get("moved_to_guess"):
        parts.append("tahmine taşındı: " + ", ".join(guard["moved_to_guess"]))
    if guard.get("dropped_negated"):
        parts.append("olumsuz kullanıldığı için çıkarıldı: " + ", ".join(guard["dropped_negated"]))
    return "; ".join(parts)


def validation_note(validation: dict | None) -> str:
    """Denetimin sonucu ve bulgu kodları (yeniden üretim ve yedek oranları buradan sayılır)."""
    if not validation or not validation.get("checked"):
        return f"yapılmadı ({(validation or {}).get('reason')})"
    codes = [f"{f['code']}/{f['action']}" for f in validation["findings"]]
    return f"{validation['result']}, {validation['attempts']} aday; bulgular: " + (
        ", ".join(codes) or "yok"
    )


def describe_turn(step: dict, trace: dict, analysis: MessageAnalysis | None, reply: str) -> str:
    strategy = trace.get("strategy", {})
    rag = trace.get("rag", {})
    llm = trace.get("llm", {})
    hyp = trace.get("hypotheses", {})
    flags = [
        name
        for name in (
            "hypothesis_instruction",
            "verification_question",
            "interpersonal_instruction",
            "no_question_turn",
            "rejection_turn",
            "perspective_allowed",
            "safety_check",
            "support_reminder",
        )
        if llm.get(name)
    ]
    docs = [
        f"{d['title']} / {d['heading']} ({d['score']:.2f})" for d in rag.get("documents", [])
    ] or [f"yok ({rag.get('reason')})"]
    analysis_json = (
        json.dumps(analysis.model_dump(mode="json"), ensure_ascii=False, indent=2)
        if analysis
        else "analiz yapılmadı"
    )
    lines = [
        f"### {step['deney']}",
        "",
        f"**Kullanıcı:** {step['metin']}",
        "",
        "**Beklenti:** " + "; ".join(step.get("beklenti", [])),
        "",
        "**1. Analiz JSON'u**",
        "",
        "```json",
        analysis_json,
        "```",
        "",
        f"**Risk:** {trace.get('risk', {}).get('level')} ({trace.get('risk', {}).get('source')})",
        "",
        "**2. Strateji ve uygunluk kontrolü**",
        "",
        f"- Strateji: {strategy.get('strategy')} (kural {strategy.get('rule_id')})",
        f"- Gerekçe: {strategy.get('rationale')}",
        f"- Kanıtlar: {'; '.join(strategy.get('evidence') or []) or 'yok'}",
        f"- Uygunluk: {strategy.get('fit')}",
        f"- Hipotezler: {json.dumps(hyp, ensure_ascii=False)}",
        f"- Doğrulatılan hipotez: {llm.get('verification_target') or 'yok'}"
        + (
            f" (yanıtta soru: {'evet' if llm.get('verification_asked') else 'hayır'})"
            if llm.get("verification_target")
            else ""
        ),
        f"- Dinleme modu: {json.dumps(trace.get('listening_mode'), ensure_ascii=False)}",
        "- Duygu denetimi (E1, analizin ham çıktısı üstte): "
        + guard_note(trace.get("emotion_guard")),
        f"- Eklenen talimatlar: {', '.join(flags) or 'yok'}",
        f"- Yanıt denetimi (Aşama 7): {validation_note(trace.get('validation'))}",
        "",
        "**3. LLM yanıtı**",
        "",
        "> " + reply.replace("\n", "\n> "),
        "",
        "**4. Bilgi tabanından gelen dokümanlar:** " + "; ".join(docs),
        "",
        "**Kesin dil işaretleri (yalnızca ölçüm):** "
        + (", ".join(assertive_phrases(reply)) or "yok"),
        "",
        "**İhtiyatlı ifadeler (yalnızca ölçüm; bağlama göre insan değerlendirir):** "
        + (", ".join(tentative_phrases(reply)) or "yok"),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--delay", type=float, default=6.0, help="mesajlar arası bekleme (sn)")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    settings = get_settings()
    settings.demo_mode = True  # karar izine otomatik düşünce ve gerekçeler de yazılsın
    plan = yaml.safe_load(args.file.read_text(encoding="utf-8"))
    llm = RecordingLLM(get_llm())
    db = get_session_factory()()
    user = User(nickname=f"deney_{uuid.uuid4().hex[:8]}", password_hash="-")
    db.add(user)
    db.commit()

    sections = [
        "# Gerçek LLM deney raporu",
        "",
        f"- Tarih: {datetime.now().isoformat(timespec='minutes')}",
        f"- Model: {llm.provider} / {llm.model}",
        f"- Deney dosyası: `{args.file}` (sentetik cümleler)",
        "",
    ]
    try:
        first = True
        for conversation_plan in plan["konusmalar"]:
            conversation = Conversation(user_id=user.id)
            db.add(conversation)
            db.commit()
            sections += [f"## {conversation_plan['aciklama']}", ""]
            for step in conversation_plan["mesajlar"]:
                if not first:
                    time.sleep(args.delay)
                first = False
                llm.last_analysis = None
                exchange = handle_message(db, conversation, step["metin"], llm)
                trace = db.scalar(
                    select(PipelineTrace.data).where(
                        PipelineTrace.message_id == exchange.assistant_message.id
                    )
                )
                section = describe_turn(
                    step, trace or {}, llm.last_analysis, exchange.assistant_message.content
                )
                print(section, flush=True)
                sections.append(section)
    finally:
        db.delete(user)  # konuşmalar, hipotezler ve izler de silinir
        db.commit()
        db.close()

    out = args.out or OUTPUT_DIR / f"deney_{datetime.now():%Y%m%d_%H%M}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sections), encoding="utf-8")
    print(f"\nRapor kaydedildi: {out}")


if __name__ == "__main__":
    main()
