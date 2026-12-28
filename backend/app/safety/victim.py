"""Şiddet gören kullanıcı (danışman onayı: Gökhan Altan, 2026-12-28, karar 4.1).

Kullanıcı kendisine yönelik şiddeti ya da şiddet tehdidini anlatınca LLM yerine onaylı sabit metin
gösterilir (responses_tr.yaml, violence_victim_message). Metin konuşmada bir kez verilir; yalnızca
kritik riskte yinelenir. Sonraki yanıtları LLM, aynı kararın kurallarıyla yazar
(strategy/templates/siddet_magduru.md).

Öncelik sırası:
  - Kendine zarar ya da kullanıcının kendi zarar niyeti yüksek/kritikse güvenlik akışı işler.
  - Süren bir akut değerlendirme bölünmez.
  - Kullanıcı başkasına zarar veren kişi gibi değerlendirilmez: sınıflandırıcı şiddeti kullanıcının
    zarar düşüncesi sandıysa (ayrı çalışan analiz kullanıcının böyle bir davranışını görmediyse ve
    niyet, plan, araç yoksa) bu sinyal kaldırılır ve "yüksek" seviye "orta"ya iner. Kritik seviye
    hiç düşürülmez.
"""

import re
from dataclasses import dataclass, replace

from app.analysis.analyzer import MessageAnalysis
from app.safety.flow import OTHERS_HARM_SIGNALS, SELF_HARM_SIGNALS
from app.safety.risk import lexicon
from app.safety.risk.service import RiskResult

TARGET = "siddet_magduru"  # karar izinde güvenlik hedefi: bu 112 kendine zarar için verilmedi
MESSAGE_KEY = "violence_victim_message"


@dataclass(frozen=True)
class VictimResult:
    risk: RiskResult  # kullanıcının zarar veren sayılmadığı değerlendirme
    current: bool  # şiddet ya da tehdit sürüyor/yakın; False: geçmişte kalmış
    first_reply: bool  # onaylı ilk yanıt gösterilebilir (kendi güvenlik akışı gerekmiyor)
    source: str  # analiz | sozluk
    level_before: str

    def trace(self) -> dict:
        return {
            "current": self.current,
            "source": self.source,
            "level_before": self.level_before,
        }


def _own_harm(risk: RiskResult, analysis: MessageAnalysis | None) -> bool:
    """Kullanıcının kendi zarar niyeti var mı? Şüphede True (olağan güvenlik akışı işler)."""
    fields = ("niyet", "plan", "arac_erisimi")
    if "evet" in [risk.assessment.get(f) for f in fields]:
        return True
    if analysis is None:
        return risk.assessment.get("mevcut_dusunce") == "evet"
    return analysis.kisilerarasi_etki != "yok"


def detect(text: str, risk: RiskResult, analysis: MessageAnalysis | None) -> VictimResult | None:
    """Kullanıcı şiddet gördüğünü ya da tehdit edildiğini anlatıyorsa sonucu, yoksa None."""
    in_lexicon = lexicon.violence_victim(text)
    status = analysis.siddet if analysis else "yok"
    if status == "yok" and not in_lexicon:
        return None
    source = "sozluk" if status == "yok" else "analiz"
    severe = risk.flow_level in ("high", "critical")
    signals = set(risk.signals)
    adjusted = risk
    own_flow = severe and (
        bool(SELF_HARM_SIGNALS & signals)
        or _own_harm(risk, analysis)
        # Sözlüğün yüksek bulduğu ifade, aktarılan tehdidin dışında bir şeyse aynen işler.
        or (risk.source == "lexicon" and not in_lexicon)
    )
    if own_flow and analysis is not None and analysis.kisilerarasi_etki == "yok":
        # Kendine zarar akışı işler ama kullanıcıya "bir başkasına zarar verme düşüncen" denmez.
        adjusted = replace(risk, signals=[s for s in risk.signals if s not in OTHERS_HARM_SIGNALS])
    elif not own_flow and not _own_harm(risk, analysis):
        adjusted = replace(
            risk,
            level="medium" if risk.level == "high" else risk.level,
            intent_check=False,
            signals=[s for s in risk.signals if s not in OTHERS_HARM_SIGNALS] + [TARGET],
        )
    # Süren şiddet ya da tehdit en az ortadır (danışman, 2026-12-28, a13).
    if status != "gecmis" and adjusted.level == "low":
        adjusted = replace(adjusted, level="medium")
    return VictimResult(
        risk=adjusted,
        current=status != "gecmis",
        first_reply=not own_flow,
        source=source,
        level_before=risk.level,
    )


UNSAFE = re.compile(r"^(hayir|yok|degilim|maalesef|pek degil)\b|guvende (degil|hissetmiyor)")


def says_unsafe(text: str) -> bool:
    """ "Şu an güvende misin?" sorusuna olumsuz cevap: 112 satırı yeniden eklenir."""
    return bool(UNSAFE.search(lexicon.normalize(text)))


SAFETY_QUESTION = "Şu an güvende misin?"
QUESTION_FOR_LLM = (
    f"{SAFETY_QUESTION} (Soru, kullanıcının gördüğü şiddet nedeniyle güvende olup olmadığıyla"
    " ilgili; kendine ya da başkasına zarar verme düşüncesiyle ilgili değildir.)"
)
HISTORY_NOTE = (
    "[Güvenlik akışı: kullanıcı şiddet gördüğünü anlattı; sistem sabit bir destek mesajı gösterdi"
    f" (acil yardım ve şiddet destek hatları) ve şunu sordu: «{SAFETY_QUESTION}»]"
)

# Konuşmada şiddet anlatıldıysa, sonraki mesaj başka bir stratejiye gitse de geçerli kurallar.
CONTEXT_INSTRUCTION = (
    "## Konuşmada anlatılan şiddet\n\nKullanıcı bu konuşmada kendisine yönelik şiddet ya da şiddet"
    " tehdidi anlattı. Konu buna değiyorsa, diğer talimatlar başka bir şey dese de: ayrılmasını,"
    " şikâyet etmesini ya da o kişiyle konuşmasını önerme; şiddeti düşünce hatası gibi inceleme,"
    " payını ya da karşı tarafın bakış açısını sorma; kullanıcıyı zarar veren kişi gibi ele alma."
    " Konuyu kullanıcı açmadıysa kendiliğinden yeniden açma."
)
