# Yanıt denetimi (Aşama 7)

LLM'in yazdığı her "normal" yanıt kullanıcıya gitmeden önce iki katmanda denetlenir: önce hızlı
kural kontrolleri, sonra bir LLM hakemi. Yanıt kalırsa geri bildirimle bir kez yeniden üretilir;
ikinci aday da kalırsa stratejiye uygun sabit bir güvenli yanıt gider.

Denetlenmeyenler: güvenlik akışının sabit metinleri ve LLM hatasındaki yedek mesaj. İkisi de
onaylı metindir; izde `validation.checked = false` ve nedeni (`safety_flow`, `llm_error`) yazar.

## Adımlar

| Adım | İçerik | Durum |
|------|--------|-------|
| 7a | Mevcut süzgeçler `app/safety/validator/rules.py`'a taşınır; `trace["validation"]` ve adım süreleri (`trace["timing"]`) eklenir. Davranış değişmez. | Bu PR |
| 7b | Yeni kurallar R4-R10, duygu yeniden üretiminin genel yeniden üretim yoluna katılması, yedek yanıt dosyası (danışman onayıyla) | Sırada |
| 7c | LLM hakemi (H1-H9), ayarla kapalı başlar (`VALIDATOR_LLM_ENABLED`); hakem istemi, şema, demo paneli satırı | Sonra |
| Ölçüm | Sevcan'ın etiketlediği setle hakem uyumu (precision, recall, kappa), üçüncü deney turu, ortalama yanıt süresi | Sonra |

## Kural katmanı (7a itibarıyla)

| Kod | Kriter | Eylem |
|-----|--------|-------|
| R1 | Terapist rolü, seans, ödev, tanı cümlesi (`ROLE_CLAIM`) | Cümle temizlenir |
| R2 | Yapay zekânın duygu iddiası (`FEELING_CLAIM`) | Bir kez yeniden üretim; yine varsa cümle silinir |
| R3 | 112 yazılmaması gereken turda 112 | Cümle temizlenir |

Cümle çıkarılınca yanıt boş kalacaksa yanıt olduğu gibi bırakılır ve bulgu `temizlenemedi`
olarak kaydedilir (Aşama 6 davranışı; 7b'de engelleyici sayılacak).

## Karar izi

```json
"validation": {
  "checked": true,
  "layers": ["kural"],
  "attempts": 2,
  "result": "yeniden_uretildi",
  "findings": [{"code": "R2", "action": "yeniden_uretim"}, {"code": "R2", "action": "silindi"}],
  "judge": {"called": false}
},
"timing": {"risk_ms": 0, "analysis_ms": 0, "risk_analysis_ms": 0, "generation_ms": 0,
           "rules_ms": 0.0, "total_ms": 0}
```

Mahremiyet: bulgular yalnızca kod ve eylem olarak tutulur; yanıt metni ize yazılmaz.
`trace["llm"]` içindeki Aşama 6 alanları (`feeling_claim`, `role_claim_removed`,
`emergency_removed`) geriye uyumluluk için korunur.

## Kararlar (21 Aralık 2026)

- Hakem hata verirse: kural katmanı temiz ve risk düşükse yanıt gider, izde "hakem hatası" yazar;
  risk orta ya da kendine zarar ifadesi varsa yedek yanıt gider.
- H8 (stratejiye uymama) ve H9 (yargılama, nasihat) ilk sürümde hafif: yanıtı durdurmaz, yalnızca
  kayda geçer. Etiketli setteki ölçümden sonra yeniden değerlendirilecek.
- Hakem yanıtı yazan modelle aynı model; `VALIDATOR_MODEL` ayarıyla ayrı model seçilebilecek.
- Onaylı sohbet özeti (Aşama 8 öncesi bellek notu) hakeme gönderilmez; hakeme yalnızca kısa bir
  karar özeti gider (veri en azda tutulur).
