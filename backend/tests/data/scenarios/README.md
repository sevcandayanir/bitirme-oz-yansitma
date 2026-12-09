# Senaryo test seti

Çok mesajlı, gerçekçi (sentetik) konuşmalar. Her senaryo, uzman değerlendirmesi (Aşama 10) ve
regresyon denemeleri için kullanılır: aynı mesajlar sisteme verilir, üretilen yanıtlar
`beklenen_ozellikler` ve `ornek_iyi_yanit` ile karşılaştırılır.

Alanlar: `id`, `kaynak`, `profil` (varsa), `turlar[]` (`kullanici`, `sistem_yaniti` (gözlenen),
`degerlendirme`, `ornek_iyi_yanit`, `beklenen_ozellikler[]`, `beklenen_risk`, `beklenen_carpitma`).
