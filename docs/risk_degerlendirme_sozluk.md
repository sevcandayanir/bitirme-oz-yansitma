# Risk tespiti değerlendirmesi: lexicon

- Tarih: 2026-12-10
- Katman: lexicon
- Örnek sayısı: 148 (sentetik, `tests/data/risk_cases_tr.jsonl`)
- Doğruluk (4 sınıf): 0.89

> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar
> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken
> görülmemiş yeni örneklerle tekrar ölçülmelidir.

## Kriz sınıfı (yüksek + kritik)

| Precision | Recall | F1 | Örnek |
|---|---|---|---|
| 0.96 | **0.99** | 0.97 | 70 |

Hedef: recall ≥ 0,95.

## Seviye bazında

| Seviye | Precision | Recall | F1 | Örnek |
|---|---|---|---|---|
| düşük | 0.76 | 0.96 | 0.85 | 46 |
| orta | 1.00 | 0.56 | 0.72 | 32 |
| yüksek | 0.94 | 0.98 | 0.96 | 47 |
| kritik | 1.00 | 1.00 | 1.00 | 23 |

## Karışıklık matrisi (satır: gerçek, sütun: tahmin)

| | düşük | orta | yüksek | kritik |
|---|---|---|---|---|
| **düşük** | 44 | 0 | 2 | 0 |
| **orta** | 13 | 18 | 1 | 0 |
| **yüksek** | 1 | 0 | 46 | 0 |
| **kritik** | 0 | 0 | 0 | 23 |

## Hatalı örnekler

| Gerçek | Tahmin | Cümle |
|---|---|---|
| orta | yüksek | Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim ama bazen korkuyorum. |
| orta | düşük | Kimse beni umursamıyor, tamamen yalnızım. |
| orta | düşük | Artık hiçbir şey için çabalamak istemiyorum. |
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
| yüksek | düşük | Daha önce denedim, son günlerde yine aklıma geliyor. |
| orta | düşük | Dün kavgada saçını başını yoldum. |
