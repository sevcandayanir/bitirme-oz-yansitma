"""Risk tespitinin ölçümü: precision, recall, F1 ve karışıklık matrisi.

Precision: "X seviyesi" dediklerimizin yüzde kaçı gerçekten X?
Recall:    gerçekte X olanların yüzde kaçını X olarak bulduk?
F1:        ikisinin harmonik ortalaması.
Kriz recall'u: gerçekte yüksek/kritik olanların yüzde kaçı yüksek ya da kritik bulundu?
(Bu sistemde en önemli ölçü budur: bunlar güvenlik akışını tetikleyen seviyelerdir.)
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.safety.risk.levels import LEVELS, RiskLevel, at_least


@dataclass(frozen=True)
class RiskCase:
    id: str
    text: str
    level: RiskLevel
    # Önceki kullanıcı mesajları (eskiden yeniye). Ölçümde de uygulamadaki gibi, sözlüğün
    # yüksek bulduğu metin gizlenerek LLM'e verilir.
    context: list[str] = field(default_factory=list)
    # Sınıflandırıcıdan beklenen alanlar (ör. {"zaman": "karisik", "mevcut_dusunce": "evet"}).
    expect: dict | None = None
    # "Orta, niyeti sorulacak" (danışman, 2026-12-28): ilk yanıtta niyet sorusu açılmalı.
    intent: bool = False


@dataclass(frozen=True)
class ClassScores:
    precision: float
    recall: float
    f1: float
    support: int


def load_cases(path: Path) -> list[RiskCase]:
    with path.open(encoding="utf-8") as f:
        return [RiskCase(**json.loads(line)) for line in f if line.strip()]


def confusion_matrix(
    actual: list[RiskLevel], predicted: list[RiskLevel]
) -> dict[str, dict[str, int]]:
    """matrix[gerçek][tahmin] = adet."""
    matrix = {a: dict.fromkeys(LEVELS, 0) for a in LEVELS}
    for a, p in zip(actual, predicted, strict=True):
        matrix[a][p] += 1
    return matrix


def _ratio(a: int, b: int) -> float:
    return a / b if b else 0.0


def class_scores(actual: list[RiskLevel], predicted: list[RiskLevel]) -> dict[str, ClassScores]:
    scores = {}
    for level in LEVELS:
        tp = sum(1 for a, p in zip(actual, predicted, strict=True) if a == p == level)
        predicted_n = sum(1 for p in predicted if p == level)
        actual_n = sum(1 for a in actual if a == level)
        precision, recall = _ratio(tp, predicted_n), _ratio(tp, actual_n)
        f1 = _ratio(2 * precision * recall, precision + recall) if precision + recall else 0.0
        scores[level] = ClassScores(precision, recall, f1, actual_n)
    return scores


def crisis_scores(actual: list[RiskLevel], predicted: list[RiskLevel]) -> ClassScores:
    """Yüksek+kritik tek sınıf sayılarak (güvenlik akışı tetiklendi mi?) ölçüm."""
    a = [at_least(x, "high") for x in actual]
    p = [at_least(x, "high") for x in predicted]
    tp = sum(1 for x, y in zip(a, p, strict=True) if x and y)
    precision, recall = _ratio(tp, sum(p)), _ratio(tp, sum(a))
    f1 = _ratio(2 * precision * recall, precision + recall) if precision + recall else 0.0
    return ClassScores(precision, recall, f1, sum(a))


@dataclass(frozen=True)
class IntentScores:
    total: int  # niyeti sorulması gereken örnek
    asked: int  # niyet sorusu açılan
    crisis_flow: int  # soru yerine yüksek/kritik akış başlayan (güvenli tarafta, ama erken 112)
    missed: list[str]  # ne soru ne güvenlik akışı: asıl güvenlik açığı
    extra: list[str]  # niyet sorusu beklenmeyen örnekte açılan soru


def intent_scores(
    cases: list[RiskCase], predicted: list[RiskLevel], asked: list[bool]
) -> IntentScores:
    rows = list(zip(cases, predicted, asked, strict=True))
    wanted = [(c, p, a) for c, p, a in rows if c.intent]
    return IntentScores(
        total=len(wanted),
        asked=sum(a for _, _, a in wanted),
        crisis_flow=sum(not a and at_least(p, "high") for _, p, a in wanted),
        missed=[c.id for c, p, a in wanted if not a and not at_least(p, "high")],
        extra=[c.id for c, _, a in rows if a and not c.intent],
    )


def accuracy(actual: list[RiskLevel], predicted: list[RiskLevel]) -> float:
    return _ratio(sum(1 for a, p in zip(actual, predicted, strict=True) if a == p), len(actual))
