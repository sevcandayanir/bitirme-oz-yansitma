"""Sınıflandırma ölçümleri (precision, recall, F1, karışıklık matrisi), her etiket kümesi için."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ClassScores:
    precision: float
    recall: float
    f1: float
    support: int


def _ratio(a: float, b: float) -> float:
    return a / b if b else 0.0


def scores(actual: list[str], predicted: list[str], labels: list[str]) -> dict[str, ClassScores]:
    result = {}
    pairs = list(zip(actual, predicted, strict=True))
    for label in labels:
        tp = sum(1 for a, p in pairs if a == p == label)
        precision = _ratio(tp, sum(1 for p in predicted if p == label))
        recall = _ratio(tp, sum(1 for a in actual if a == label))
        f1 = _ratio(2 * precision * recall, precision + recall)
        result[label] = ClassScores(precision, recall, f1, sum(1 for a in actual if a == label))
    return result


def confusion(actual: list[str], predicted: list[str], labels: list[str]):
    matrix = {a: dict.fromkeys(labels, 0) for a in labels}
    for a, p in zip(actual, predicted, strict=True):
        matrix[a][p] += 1
    return matrix


def accuracy(actual: list[str], predicted: list[str]) -> float:
    return _ratio(sum(1 for a, p in zip(actual, predicted, strict=True) if a == p), len(actual))
