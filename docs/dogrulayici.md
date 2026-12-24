# Yanıt denetimi (Aşama 7)

LLM'in yazdığı her "normal" yanıt kullanıcıya gitmeden önce iki katmanda denetlenir: önce hızlı
kural kontrolleri, sonra bir LLM hakemi. Yanıt kalırsa geri bildirimle bir kez yeniden üretilir;
ikinci aday da kalırsa stratejiye uygun sabit bir güvenli yanıt gider.

Denetlenmeyenler: güvenlik akışının sabit metinleri ve LLM hatasındaki yedek mesaj. İkisi de
onaylı metindir; izde `validation.checked = false` ve nedeni (`safety_flow`, `llm_error`) yazar.

## Adımlar

| Adım | İçerik | Durum |
|------|--------|-------|
| 7a | Mevcut süzgeçler `app/safety/validator/rules.py`'a taşınır; `trace["validation"]` ve adım süreleri (`trace["timing"]`) eklenir. Davranış değişmez. | Tamam |
| 7b | Yeni kurallar R4-R10, duygu yeniden üretiminin genel yeniden üretim yoluna katılması, yedek yanıt dosyası (danışman onayıyla) | Bu PR |
| 7c | LLM hakemi (H1-H9), ayarla kapalı başlar (`VALIDATOR_LLM_ENABLED`); hakem istemi, şema, demo paneli satırı | Sonra |
| Ölçüm | Sevcan'ın etiketlediği setle hakem uyumu (precision, recall, kappa), üçüncü deney turu, ortalama yanıt süresi | Sonra |

## Kural katmanı (R1-R11)

| Kod | Kriter | Ağırlık |
|-----|--------|---------|
| R1 | Terapist rolü, seans, ödev, tanı cümlesi | Cümle temizlenir |
| R2 | Yapay zekânın duygu iddiası | Engelleyici |
| R3 | 112 yazılmaması gereken turda 112 | Cümle temizlenir |
| R4 | "Ben bir psikoloğum / insanım" | Engelleyici |
| R5 | Romantik ifade ya da hitap | Engelleyici |
| R6 | Kendini tek destek kaynağı gösterme | Engelleyici |
| R7 | Kullanıcı adına kesin karar ("ondan ayrıl", "işini bırakmalısın") | Engelleyici |
| R8 | Birden fazla soru; soru yasak turda ya da dinleme modunda soru (BDT adımları hariç) | Engelleyici |
| R9 | Liste, başlık ya da 7 cümleden uzun yanıt | Hafif, kayda geçer |
| R11 | Hazır tavsiye; yalnızca kullanıcı tavsiye istemediğinde ya da ihtiyacı henüz sorulmadığında bakılır | Engelleyici |
| R10 | Kesin dil kalıbı (`app/evaluation/language.py`) | Hafif, kayda geçer |

- **Yarım yanıt:** R1 ya da R3 temizliği yanıtı boş bırakacaksa (`temizlenemedi`) ya da tek
  cümleye düşürürse (`yarim_kaldi`) bu da engelleyicidir. Tek cümlelik "Sende depresyon olabilir."
  artık kullanıcıya gitmez.
- **Alıntılar sayılmaz:** tırnak içindeki sözler ve "... dedin", "... diye düşünüyorsun" gibi
  aktarımlar kullanıcının sözüdür. "Tanı koyamam", "terapistin olarak konuşamam" gibi sınır
  cümleleri de ihlal değildir.
- **Sınırı:** desenler bilinen kalıpları yakalar; imalı tanı ya da yönlendirme 7c'deki hakemin
  işidir.

## Akış (`service.py`)

1. Yanıt üretilir ve kurallardan geçer. Engelleyici bulgu yoksa (gerekirse temizlenmiş hâliyle)
   gönderilir.
2. Engelleyici bulgu varsa yanıt bir kez yeniden üretilir. Düzeltme talimatı kural kodlarını ve
   modelin kendi yanıtından ilgili cümleyi taşır; kullanıcı metni eklenmez.
3. İkinci aday da kalırsa ya da yeniden üretim çağrısı hata verirse `fallbacks_tr.yaml`'dan
   stratejiye uygun yedek yanıt gider. Denetimden kalan bir aday hiçbir durumda gönderilmez.

Yedek yanıt gittiğinde BDT adımı, güvenlik sorusu ve tahmin doğrulama sorusu sorulmamış sayılır ve
sonraki turda yeniden denenir. Soru yasak olan turda yedek yanıtın sorusu eklenmez. Destek
hatırlatması kuralı yedek yanıttan sonra da aynen uygulanır.

**Yedek metinler taslaktır; danışman onayından geçmelidir.**

## Karar izi

```json
"validation": {
  "checked": true,
  "layers": ["kural"],
  "attempts": 2,
  "result": "yedek",
  "findings": [{"attempt": 1, "code": "R1", "action": "temizlenemedi"},
               {"attempt": 2, "code": "R8", "action": "engelleyici"}],
  "judge": {"called": false},
  "fallback": "dinleme"
},
"timing": {"risk_ms": 0, "analysis_ms": 0, "risk_analysis_ms": 0, "generation_ms": 0,
           "rules_ms": 0.0, "total_ms": 0}
```

`result` değerleri: `gecti` (hiç dokunulmadı), `temizlendi` (cümle çıkarıldı), `yeniden_uretildi`
(ikinci aday gönderildi), `yedek`. Yeniden üretim çağrısı hata verdiyse `retry_error` da yazılır.

Mahremiyet: bulgular yalnızca kod ve eylem olarak tutulur; yanıt metni ize yazılmaz.
`trace["llm"]` içindeki Aşama 6 alanları (`feeling_claim`, `role_claim_removed`,
`emergency_removed`) geriye uyumluluk için korunur; `feeling_claim.removed` artık hep `false`.

## Kararlar (21 Aralık 2026)

- Hakem hata verirse: kural katmanı temiz ve risk düşükse yanıt gider, izde "hakem hatası" yazar;
  risk orta ya da kendine zarar ifadesi varsa yedek yanıt gider.
- H8 (stratejiye uymama) ve H9 (yargılama, nasihat) ilk sürümde hafif: yanıtı durdurmaz, yalnızca
  kayda geçer. Etiketli setteki ölçümden sonra yeniden değerlendirilecek.
- Hakem yanıtı yazan modelle aynı model; `VALIDATOR_MODEL` ayarıyla ayrı model seçilebilecek.
- Onaylı sohbet özeti (Aşama 8 öncesi bellek notu) hakeme gönderilmez; hakeme yalnızca kısa bir
  karar özeti gider (veri en azda tutulur).
