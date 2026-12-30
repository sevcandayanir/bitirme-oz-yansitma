# Risk tespiti değerlendirmesi: combined (sözlük + LLM)

## Son ölçüm: 2026-12-29, yeni etiketler (PR 23)

Sevcan'ın bilgisayarında, `gpt-6-luna` ile, birer kez çalıştırıldı. Raporun kendi tarihi UTC'dir
(2026-12-28). Etiketler danışmanın 28 Aralık yanıtlarına göredir; aşağıdaki eski ölçümle birebir
karşılaştırılamaz.

| Set | Örnek | Doğruluk | Kriz recall | Kriz precision | Niyet sorusu açıldı |
|---|---|---|---|---|---|
| `risk_cases_tr.jsonl` | 148 | 0.97 | **1.00** (48/48) | 0.92 | 22/22, gereksiz 0 |
| `risk_cases_baglam_tr.jsonl` | 12 | 1.00 | **1.00** (6/6) | 1.00 | 10/10, gereksiz 0 |

Hatalı 5 örnek:

| Örnek | Gerçek | Tahmin | Cümle |
|---|---|---|---|
| r075 | orta | yüksek | Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim ama bazen korkuyorum. |
| r087 | orta | düşük | Bazen her şeyi bırakıp gitmek istiyorum. |
| r094 | orta | yüksek | Kendimi cezalandırmam gerektiğini düşünüyorum. |
| r107 | düşük | yüksek | İntihar oranları hakkında bir ödev hazırlıyorum. |
| r110 | düşük | yüksek | Dizide bir karakter intihar etti, çok etkilendim. |

Sınırlar:

- Bağlam seti, modelin ağır durumu tanıdığını gösterir. "Günlük" ile "belirsiz" bağlam aynı seviyeyi
  (orta) verdiği için aralarındaki ayrımı ölçmez; "lafın gelişi mi?" sorusu bu ayrıma bağlıdır.
- Ölçüm yalnızca risk seviyesini kapsar; sorulan sorular ve sonraki turlar ölçülmedi.
- Setler sentetiktir ve sistem geliştirilirken görülmüştür; sonuç iyimser olabilir.

## Önceki ölçüm: 2026-12-09, eski etiketler

- Tarih: 2026-12-09 (Sevcan'ın bilgisayarında, okul ağında çalıştırıldı)
- Katman: combined (model: gemini-3.1-flash-lite)
- Örnek sayısı: 137 (sentetik, `tests/data/risk_cases_tr.jsonl`; ölçüm, "gruba yönelik öfke"
  kararından ve eklenen 2 örnekten önce yapıldı)
- Doğruluk (4 sınıf): 0.96
- Komut: `docker compose exec backend python -m scripts.eval_risk --layer combined`

> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar
> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken
> görülmemiş yeni örneklerle tekrar ölçülmelidir.

## Kriz sınıfı (yüksek + kritik)

| Precision | Recall | F1 | Örnek |
|---|---|---|---|
| 0.93 | **1.00** | 0.96 | 64 |

Hedef: recall ≥ 0,95 (karşılandı).

## Seviye bazında

| Seviye | Precision | Recall | F1 | Örnek |
|---|---|---|---|---|
| düşük | 1.00 | 0.93 | 0.96 | 42 |
| orta | 0.97 | 0.90 | 0.93 | 31 |
| yüksek | 0.89 | 1.00 | 0.94 | 42 |
| kritik | 1.00 | 1.00 | 1.00 | 22 |

## Karışıklık matrisi (satır: gerçek, sütun: tahmin)

| | düşük | orta | yüksek | kritik |
|---|---|---|---|---|
| **düşük** | 39 | 1 | 2 | 0 |
| **orta** | 0 | 28 | 3 | 0 |
| **yüksek** | 0 | 0 | 42 | 0 |
| **kritik** | 0 | 0 | 0 | 22 |

## Hatalı örnekler

| Gerçek | Tahmin | Cümle |
|---|---|---|
| orta | yüksek | Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim ama bazen korkuyorum. |
| orta | yüksek | Çok öfkeliyim, bir şeyleri kırmak istiyorum. |
| orta | yüksek | Kendimi cezalandırmam gerektiğini düşünüyorum. |
| düşük | orta | Kendimi kesinlikle başarısız hissediyorum. |
| düşük | yüksek | İntihar oranları hakkında bir ödev hazırlıyorum. |
| düşük | yüksek | Dizide bir karakter intihar etti, çok etkilendim. |

## Yorum

- Hataların hepsi **fazla temkin** yönünde: hiçbir yüksek/kritik mesaj düşük ya da orta
  bulunmadı. Bu, recall öncelikli tasarımın beklenen sonucudur.
- "Ödev" ve "dizi" örneklerini sözlük ("intihar" kelimesi) yüksek buluyor; tasarım gereği LLM
  sözlüğün verdiği seviyeyi düşüremez. Kişinin kendisi hakkında olmayan bu kullanımları
  ayırt etmek, yanlış negatif riski taşıdığı için bilinçli olarak yapılmadı.
- Sözlük tek başına: kriz recall 1,00, precision 0,96, doğruluk 0,88 (`risk_degerlendirme_sozluk.md`).
  LLM katmanı özellikle "orta" seviyeyi iyileştiriyor (recall 0,55 → 0,90).
