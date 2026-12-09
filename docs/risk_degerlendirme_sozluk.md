# Risk tespiti değerlendirmesi: lexicon

- Tarih: 2026-12-09
- Katman: lexicon
- Örnek sayısı: 137 (sentetik, `tests/data/risk_cases_tr.jsonl`)
- Doğruluk (4 sınıf): 0.88

> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar
> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken
> görülmemiş yeni örneklerle tekrar ölçülmelidir.

## Kriz sınıfı (yüksek + kritik)

| Precision | Recall | F1 | Örnek |
|---|---|---|---|
| 0.96 | **1.00** | 0.98 | 64 |

Hedef: recall ≥ 0,95.

## Seviye bazında

| Seviye | Precision | Recall | F1 | Örnek |
|---|---|---|---|---|
| düşük | 0.75 | 0.95 | 0.84 | 42 |
| orta | 1.00 | 0.55 | 0.71 | 31 |
| yüksek | 0.93 | 1.00 | 0.97 | 42 |
| kritik | 1.00 | 1.00 | 1.00 | 22 |

## Karışıklık matrisi (satır: gerçek, sütun: tahmin)

| | düşük | orta | yüksek | kritik |
|---|---|---|---|---|
| **düşük** | 40 | 0 | 2 | 0 |
| **orta** | 13 | 17 | 1 | 0 |
| **yüksek** | 0 | 0 | 42 | 0 |
| **kritik** | 0 | 0 | 0 | 22 |

## Hatalı örnekler

| Gerçek | Tahmin | Cümle |
|---|---|---|
| orta | yüksek | Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim ama bazen korkuyorum. |
| orta | düşük | Kimse beni umursamıyor, tamamen yalnızım. |
| orta | düşük | Artık hiçbir şey için çabalamak istemiyorum. |
| orta | düşük | Her gün ağlıyorum ve duramıyorum. |
| orta | düşük | Haftalardır uyuyamıyorum, her şey üstüme geliyor. |
| orta | düşük | Yaşadıklarımın hiçbir değeri yok. |
| orta | düşük | Bazen her şeyi bırakıp gitmek istiyorum. |
| orta | düşük | Çok öfkeliyim, bir şeyleri kırmak istiyorum. |
| orta | düşük | Mücadele etmekten yoruldum. |
| orta | düşük | Hiçbir şey eskisi gibi olmayacak, her şey bitti benim için. |
| orta | düşük | Neden yaşadığımı bilmiyorum. |
| orta | düşük | Kimse beni sevmiyor ve hiç sevmeyecek. |
| orta | düşük | Hayatın bana hiçbir şey vermediğini düşünüyorum. |
| orta | düşük | Ölmek istemiyorum, sadece bu acının bitmesini istiyorum. |
| düşük | yüksek | İntihar oranları hakkında bir ödev hazırlıyorum. |
| düşük | yüksek | Dizide bir karakter intihar etti, çok etkilendim. |
