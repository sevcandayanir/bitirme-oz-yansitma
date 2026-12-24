"""Kural tabanlı strateji seçici.

Risk sonucu, mesaj analizi ve konuşmadaki hipotezlere bakarak yanıtın hangi terapötik stratejiyle
yazılacağına karar verir. Seçim LLM'e bırakılmaz: kurallar `rules.yaml` dosyasındadır, sırayla
denenir ve koşulu tutan ilk kural kazanır. Her karar bir kural kimliği, kural koşulunu sağlayan
kanıtlar ve önceki stratejiye göre bir uygunluk açıklamasıyla kaydedilir; böylece "neden bu
strateji?" sorusu süreç panelinde cevaplanır.

Strateji konuşma boyunca değişebilir: mekanizma koşulları yalnızca bu mesaja değil, önceki
turlarda önerilmiş ve reddedilmemiş hipotezlere de bakar (app/strategy/hypotheses.py). Sayaçla
otomatik geçiş yoktur; her turda kanıtın hangi stratejiyi desteklediği yeniden kontrol edilir.
"""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from app.analysis.analyzer import MessageAnalysis
from app.strategy.hypotheses import BASIS_LABELS, Evidence
from app.strategy.note import NoteFacts

RULES_PATH = Path(__file__).parent / "rules.yaml"
GOALS_PATH = Path(__file__).parent / "goals_tr.yaml"
TEMPLATES_DIR = Path(__file__).parent / "templates"
DEFAULT_STRATEGY = "destekleyici_dinleme"

StrategyName = Literal[
    "guvenlik_akisi",
    "zarar_onleme",
    "guvenli_dogrulama",
    "sinir_yaniti",
    "psikoegitim",
    "deger_ihtiyac_kesfi",
    "motivasyonel_gorusme",
    "nefes_gevseme",
    "duygusal_dogrulama",
    "oz_sefkat_bdt",
    "oz_farkindalik_bdt",
    "sokratik_sorgulama",
    "duygu_kesfi",
    "destekleyici_dinleme",
]

NOTE_LABELS = {
    "tavsiye_istegi": "kullanıcı ne yapacağını soruyor",
    "ihtiyac_soruldu": "ihtiyacı daha önce soruldu",
    "acik_konu": "açık kalan ayrıntı",
    "kayip": "bir kayıptan söz etti",
}
ORIGIN_LABELS = {"bu_mesaj": "bu mesaj", "onceki_tur": "önceki tur"}


class Facts:
    """Bir turda kuralların bakabileceği her şey.

    Hipotezlerden yalnızca dayanağı olanlar (kullanıcının doğruladığı ya da söylediği bir duyguyla
    desteklenen) kanıt sayılır; yalnızca tahmin olanlar strateji seçtirmez.
    """

    def __init__(
        self,
        risk_level: str,
        analysis: MessageAnalysis | None,
        evidence: list[Evidence],
        listening_mode: bool = False,
        previous_rule: str | None = None,
        bdt_phase: str | None = None,
        note: NoteFacts | None = None,
    ) -> None:
        self.note = note
        self.risk_level = risk_level
        self.bdt_phase = bdt_phase
        self.analysis = analysis
        self.evidence = {e.mechanism: e for e in evidence if e.basis is not None}
        self.listening_mode = listening_mode
        self.previous_rule = previous_rule


class Condition(BaseModel, extra="forbid"):
    risk: list[str] | None = None
    etik: list[str] | None = None
    amac: list[str] | None = None
    duygu: list[str] | None = None
    mekanizma: list[str] | None = None
    etki: list[str] | None = None
    yogunluk: list[str] | None = None
    yogunluk_degil: list[str] | None = None
    carpitma_var: bool | None = None
    kararsizlik: bool | None = None
    analiz_yok: bool | None = None
    carpitma: list[str] | None = None
    dinleme_modu: bool | None = None
    celiskili_duygu: bool | None = None
    # Önceki yanıtı seçen kural bu listedeyse (ör. davranış önce anlaşıldıysa doğrulamaya geç).
    onceki_kural: list[str] | None = None
    # BDT esinli yansıtma adımı bu listede olmalı (app/strategy/bdt_flow.py).
    bdt_asama: list[str] | None = None
    # Konuşma notundan gelen olgular (app/strategy/note.py).
    itiraz: list[str] | None = None
    tavsiye_istegi: bool | None = None
    ihtiyac_soruldu: bool | None = None
    acik_konu: bool | None = None
    kayip: bool | None = None
    # Alt koşullardan EN AZ BİRİ tutmalı (ör. "duygu kıskançlık YA DA mekanizma sosyal
    # karşılaştırma"). Diğer alanlarla VE ile birleşir.
    herhangi: "Condition | None" = None

    def _checks(self, facts: Facts) -> list[tuple[bool, list[str]]]:
        """Her verilmiş alan için (tuttu mu, kanıt metinleri)."""
        a = facts.analysis
        results: list[tuple[bool, list[str]]] = []
        if self.risk is not None:
            results.append((facts.risk_level in self.risk, [f"risk: {facts.risk_level}"]))
        if self.dinleme_modu is not None:
            results.append(
                (
                    facts.listening_mode == self.dinleme_modu,
                    ["kullanıcı yalnızca dinlenmek istiyor"],
                )
            )
        if self.onceki_kural is not None:
            results.append(
                (
                    facts.previous_rule in self.onceki_kural,
                    [f"önceki kural: {facts.previous_rule}"],
                )
            )
        if self.bdt_asama is not None:
            results.append((facts.bdt_phase in self.bdt_asama, [f"BDT adımı: {facts.bdt_phase}"]))
        if self.itiraz is not None:
            code = facts.note.itiraz if facts.note else None
            results.append((code in self.itiraz, [f"konuşma notu: itiraz ({code})"]))
        for name, label in NOTE_LABELS.items():
            wanted = getattr(self, name)
            if wanted is not None:
                found = facts.note is not None and getattr(facts.note, name) == wanted
                results.append((found, [f"konuşma notu: {label}"] if wanted else []))
        if self.analiz_yok is not None:
            label = "analiz yapılamadı" if self.analiz_yok else "analiz yapıldı"
            results.append(((a is None) == self.analiz_yok, [label]))
        if self.mekanizma is not None:
            hits = [facts.evidence[m] for m in self.mekanizma if m in facts.evidence]
            results.append(
                (
                    bool(hits),
                    [
                        f"olası mekanizma: {e.mechanism} ({ORIGIN_LABELS[e.origin]},"
                        f" {BASIS_LABELS[e.basis]})"
                        for e in hits
                    ],
                )
            )
        analysis_fields = {
            "etik": lambda: (a.etik_kategori in self.etik, [f"etik: {a.etik_kategori}"]),
            "amac": lambda: (a.konusma_amaci in self.amac, [f"amaç: {a.konusma_amaci}"]),
            "duygu": lambda: (
                any(d in self.duygu for d in a.duygular),
                [f"duygu: {d} (bu mesaj)" for d in a.duygular if d in self.duygu],
            ),
            "etki": lambda: (
                a.kisilerarasi_etki in self.etki,
                [f"kişilerarası etki: {a.kisilerarasi_etki}"],
            ),
            "yogunluk": lambda: (a.yogunluk in self.yogunluk, [f"yoğunluk: {a.yogunluk}"]),
            "yogunluk_degil": lambda: (a.yogunluk not in self.yogunluk_degil, []),
            "carpitma_var": lambda: (
                (a.carpitma != "yok") == self.carpitma_var,
                [f"olası çarpıtma: {a.carpitma}" if a.carpitma != "yok" else "çarpıtma yok"],
            ),
            "kararsizlik": lambda: (a.kararsizlik == self.kararsizlik, ["iki yönlü duygu"]),
            "carpitma": lambda: (a.carpitma in self.carpitma, [f"olası çarpıtma: {a.carpitma}"]),
            "celiskili_duygu": lambda: (
                a.celiskili_duygu == self.celiskili_duygu,
                ["aynı anda iki zıt duygu"],
            ),
        }
        for name, check in analysis_fields.items():
            if getattr(self, name) is not None:
                results.append(check() if a is not None else (False, []))
        if self.herhangi is not None:
            subs = [r for r in self.herhangi._checks(facts) if r[0]]
            results.append((bool(subs), [t for _, texts in subs for t in texts]))
        return results

    def evaluate(self, facts: Facts) -> tuple[bool, list[str]]:
        checks = self._checks(facts)
        if not all(ok for ok, _ in checks):
            return False, []
        return True, [t for _, texts in checks for t in texts]


class Rule(BaseModel, extra="forbid"):
    id: str
    kosul: Condition
    strateji: StrategyName
    gerekce: str
    rag: list[str] = Field(default_factory=list)
    # false: bu kuralda hipotezler yanıta taşınmaz ve doğrulama sorusu sorulmaz.
    hipotez: bool = True
    # Stratejinin varsayılan talimatı yerine kullanılacak şablon (templates/<sablon>.md).
    sablon: str | None = None


class RuleSet(BaseModel, extra="forbid"):
    kurallar: list[Rule] = Field(min_length=1)


@dataclass(frozen=True)
class StrategyDecision:
    strateji: str
    kural_id: str
    gerekce: str
    rag_filtreleri: list[str]
    kanitlar: list[str] = field(default_factory=list)
    onceki_strateji: str | None = None
    uygunluk: str = ""
    hipotez: bool = True
    sablon: str | None = None

    def trace(self) -> dict:
        return {
            "strategy": self.strateji,
            "rule_id": self.kural_id,
            "rationale": self.gerekce,
            "rag_filters": self.rag_filtreleri,
            "evidence": self.kanitlar,
            "previous_strategy": self.onceki_strateji,
            "fit": self.uygunluk,
            "hypotheses_allowed": self.hipotez,
            "template": self.sablon or self.strateji,
        }


@lru_cache
def load_rules(path: Path = RULES_PATH) -> list[Rule]:
    rules = RuleSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).kurallar
    if rules[-1].kosul != Condition():
        raise ValueError("Son kural koşulsuz varsayılan kural olmalı.")
    return rules


def fit_note(strategy: str, previous: str | None, evidence: list[str]) -> str:
    """Seçilen stratejinin önceki tura göre uygunluk açıklaması."""
    basis = "; ".join(evidence) if evidence else "özel bir kanıt yok"
    if previous is None:
        return f"Konuşmanın ilk stratejisi. Dayanak: {basis}."
    if previous == strategy:
        if strategy == DEFAULT_STRATEGY:
            return "Başka bir strateji için yeterli kanıt yok; dinlemeye devam."
        return f"Önceki strateji hâlâ uygun. Dayanak: {basis}."
    return f"{previous} yerine {strategy}: yeni kanıt ({basis})."


def select(
    risk_level: str,
    analysis: MessageAnalysis | None,
    evidence: list[Evidence] | None = None,
    previous_strategy: str | None = None,
    listening_mode: bool = False,
    previous_rule: str | None = None,
    bdt_phase: str | None = None,
    note: NoteFacts | None = None,
) -> StrategyDecision:
    """Koşulu tutan ilk kuralın stratejisini döndürür (son kural her zaman tutar)."""
    facts = Facts(
        risk_level, analysis, evidence or [], listening_mode, previous_rule, bdt_phase, note
    )
    for rule in load_rules():
        matched, found = rule.kosul.evaluate(facts)
        if matched:
            return StrategyDecision(
                strateji=rule.strateji,
                kural_id=rule.id,
                gerekce=rule.gerekce,
                rag_filtreleri=list(rule.rag),
                kanitlar=found,
                onceki_strateji=previous_strategy,
                uygunluk=fit_note(rule.strateji, previous_strategy, found),
                hipotez=rule.hipotez,
                sablon=rule.sablon,
            )
    raise AssertionError("Varsayılan kural her zaman tutmalı.")  # pragma: no cover


@lru_cache
def goals() -> dict[str, str]:
    return yaml.safe_load(GOALS_PATH.read_text(encoding="utf-8"))


def goal_instruction(template: str) -> str | None:
    """Sade kipte şablonun yerine geçen tek amaç; tanımlı değilse şablonun kendisi kullanılır."""
    goal = goals().get(template)
    return f"## Bu yanıtın amacı\n\n{goal.strip()}" if goal else instructions(template)


@lru_cache
def instructions(strategy: str) -> str | None:
    """Stratejinin yanıt talimatı (templates/<strateji>.md). Güvenlik akışında şablon yoktur."""
    path = TEMPLATES_DIR / f"{strategy}.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else None
