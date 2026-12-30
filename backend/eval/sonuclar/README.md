# Ölçüm sonuçları

- `sohbet_*.json`: `python -m scripts.eval_dialogue` (otomatik denetimler)
- `form_<tarih>/`: 1-5 puanlı Google Form (`bash backend/scripts/mac_olcum.sh`). `eski.json`,
  `yeni.json`, `yeni_gemini.json` yanıtlar, süre ve maliyet; `form.gs` form betiği; `anahtar_ACMA.json`
  harflerin sürümleri; `sonuc.md` puan özeti (`python -m scripts.form_sonuc <klasör>`)
- `kisiler_*.html`: uydurma kişilerle sohbet testi (`python -m scripts.kisi_testi`)
- `deney_*.md`: Aşama 6'nın ilk sürümünün deney raporları (9 ve 24 Aralık). Üreten betik ve ölçtüğü
  strateji seçici kaldırıldı; raporlar karşılaştırma için duruyor.
