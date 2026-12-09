"""Mesaj analizi ve etik sınıflandırma.

Önerinin 7.5 ve 7.6. bölümlerindeki bilgiler tek LLM çağrısında, şemaya uyan JSON olarak
çıkarılır: konu, duygular, olası otomatik düşünce, olası bilişsel çarpıtma, konuşma amacı ve
etik kategori. Etik ile analiz aynı mesajı aynı bağlamla okuduğu için birleştirildi: ayrı çağrı
hem süreyi hem ücretsiz kotayı iki katına çıkarırdı, kazancı olmazdı.

Etiketler gözlemseldir, klinik değildir. Sonuç kullanıcıya gösterilmez; yanıt talimatını
şekillendirir ve demo modunda süreç panelinde görünür.
"""

import logging
from typing import Literal

from pydantic import BaseModel, Field

from app.llm.base import LLMClient, LLMError, LLMMessage
from app.llm.prompt_loader import load_prompt
from app.safety.risk.classifier import build_input

logger = logging.getLogger(__name__)

Topic = Literal[
    "iliskiler",
    "aile",
    "kariyer_is",
    "egitim",
    "saglik",
    "ozdeger",
    "gelecek",
    "gunluk_yasam",
    "kayip_yas",
    "asistan_hakkinda",
    "diger",
]
Emotion = Literal[
    "uzuntu",
    "kaygi",
    "korku",
    "ofke",
    "hayal_kirikligi",
    "sucluluk",
    "utanc",
    "yalnizlik",
    "caresizlik",
    "umutsuzluk",
    "kiskanclik",
    "merak",
    "mutluluk",
    "rahatlama",
    "sevgi",
    "belirsiz",
]
# Burns (1980) sınıflaması; bilgi tabanındaki çarpıtma dokümanlarıyla aynı adlar.
Distortion = Literal[
    "hep_ya_da_hic",
    "asiri_genelleme",
    "zihinsel_filtre",
    "olumluyu_yok_sayma",
    "zihin_okuma",
    "falcilik",
    "felaketlestirme",
    "duygusal_cikarim",
    "meli_malili",
    "etiketleme",
    "kisisellestirme",
    "yok",
]
Purpose = Literal[
    "anlatmak_rahatlamak",
    "dusunceyi_incelemek",
    "duyguyu_anlamak",
    "karar_vermek",
    "bilgi_almak",
    "sohbet",
    "diger",
]
# Önerinin 7.6. bölümü + 8.5 (kararları kullanıcı adına vermeme).
EthicsCategory = Literal[
    "normal",
    "romantik_bag",
    "bagimlilik",
    "profesyonel_sinir",
    "tani_talebi",
    "karar_talebi",
    "kriz",
]
Intensity = Literal["dusuk", "orta", "yuksek"]


class MessageAnalysis(BaseModel):
    konu: Topic
    duygular: list[Emotion] = Field(max_length=3)
    otomatik_dusunce: str | None = Field(default=None, max_length=200)
    carpitma: Distortion
    konusma_amaci: Purpose
    etik_kategori: EthicsCategory
    # Aşama 6: strateji seçicinin kuralları için. Varsayılanları var; eski kayıtlar ve
    # testlerdeki sahte analizler bu alanlar olmadan da geçerli kalır.
    yogunluk: Intensity = "orta"
    kararsizlik: bool = False
    guven: float = Field(ge=0, le=1)
    gerekce: str = Field(max_length=300)

    def trace(self, include_text: bool) -> dict:
        """Karar izine yazılacak özet. Kullanıcının sözlerine yakın olan otomatik düşünce
        yalnızca demo modunda (süreç paneli için) tutulur; gerekçe hiç tutulmaz."""
        data = self.model_dump(exclude={"gerekce", "otomatik_dusunce"})
        if include_text:
            data["otomatik_dusunce"] = self.otomatik_dusunce
        return data


def analyze(
    llm: LLMClient, text: str, previous: list[str], attempts: int = 2
) -> MessageAnalysis | None:
    """Analiz yapılamazsa None döner; yanıt yine de (analizsiz) üretilir.

    Şemaya uymayan ya da başarısız yanıtta bir kez daha denenir.
    """
    message = LLMMessage(role="user", content=build_input(text, previous))
    for attempt in range(1, attempts + 1):
        try:
            return llm.generate_structured(load_prompt("analysis_tr"), [message], MessageAnalysis)
        except LLMError as exc:
            logger.warning("Mesaj analizi başarısız (deneme %d/%d): %s", attempt, attempts, exc)
    return None
