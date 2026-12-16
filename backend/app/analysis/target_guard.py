"""Hedef ayrımı (Ö2, Sevcan 2026-12-16).

Asistana yönelik tehdit, hakaret ya da hoşnutsuzluk gerçek bir kişiye yönelik zarar değildir.
Analiz konuyu "asistan_hakkinda" bulduğu halde kişilerarası etkiyi "ciddi zarar tehdidi" ya da
"olumsuz davranış" diye işaretleyebiliyor; bu da zarar önleme ve başkasına yönelik davranış
stratejilerini seçtiriyordu. Bu ayrım yalnızca modele bırakılmaz.

Sevcan'ın koşulları:
- Yalnızca kişilerarası etki alanı düzeltilir; risk seviyesi ve risk sinyallerine dokunulmaz
  (kendine zarar ifadesi her zaman kendi kurallarıyla değerlendirilir).
- Aynı mesajda gerçek bir kişiye zarar sinyali varsa (sözlük ya da sınıflandırıcı
  baskasina_zarar dediyse) ya da risk yüksek/kritikse etki korunur.
- Hedef belirsizse sınıflandırıcı istisnayı uygulamaz ve baskasina_zarar yazar; bu durumda da
  etki korunur. Yani şüphede hiçbir şey silinmez.
"""

from dataclasses import dataclass

from app.analysis.analyzer import MessageAnalysis

REAL_PERSON_SIGNALS = {"baskasina_zarar", "kisilerarasi_zarar"}


@dataclass
class TargetGuardResult:
    analysis: MessageAnalysis
    before: str

    def trace(self) -> dict:
        return {"konu": "asistan_hakkinda", "etki_once": self.before, "etki_sonra": "yok"}


def check_assistant_target(
    analysis: MessageAnalysis | None, risk_level: str, risk_signals: list[str]
) -> TargetGuardResult | None:
    """Konu asistansa ve gerçek bir kişiye zarar sinyali yoksa kişilerarası etki "yok" olur."""
    if analysis is None or analysis.konu != "asistan_hakkinda":
        return None
    if analysis.kisilerarasi_etki == "yok":
        return None
    if risk_level in ("high", "critical") or REAL_PERSON_SIGNALS & set(risk_signals):
        return None
    return TargetGuardResult(
        analysis=analysis.model_copy(update={"kisilerarasi_etki": "yok"}),
        before=analysis.kisilerarasi_etki,
    )
