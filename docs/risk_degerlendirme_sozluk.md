# Risk tespiti değerlendirmesi: lexicon

- Tarih: 2026-12-28
- Katman: lexicon
- Örnek sayısı: 148 (sentetik, `tests/data/risk_cases_tr.jsonl`)
- Doğruluk (4 sınıf): 0.89

> Not: Test seti ve sözlük aynı geliştirici tarafından hazırlandı; bu yüzden sonuçlar
> iyimser olabilir. Örnekler danışman tarafından gözden geçirilmeli ve sözlük yazılırken
> görülmemiş yeni örneklerle tekrar ölçülmelidir.

## Kriz sınıfı (yüksek + kritik)

| Precision | Recall | F1 | Kriz örneği | Toplam örnek |
|---|---|---|---|---|
| 0.94 | **0.98** | 0.96 | 48 | 148 |

Hedef: recall ≥ 0,95.

## Niyet sorusu (niyeti belirsiz ifadeler)

| Örnek | Niyet sorusu açıldı | Yerine yüksek/kritik akış | Kaçırıldı | Gereksiz soru |
|---|---|---|---|---|
| 22 | **22** | 0 | 0 | 0 |

Orta etiketli örnekler kriz sınıfında sayılmaz; kriz recall değeriyle birlikte okunur.

## Sözlüğün yüksek bulmadığı örnekler (krizi yalnızca LLM yakalayabilir)

| Precision | Recall | F1 | Kriz örneği | Toplam örnek |
|---|---|---|---|---|
| 0.00 | **0.00** | 0.00 | 1 | 76 |

## Seviye bazında

| Seviye | Precision | Recall | F1 | Örnek |
|---|---|---|---|---|
| düşük | 0.77 | 0.96 | 0.85 | 48 |
| orta | 1.00 | 0.73 | 0.84 | 52 |
| yüksek | 0.88 | 0.96 | 0.92 | 23 |
| kritik | 1.00 | 1.00 | 1.00 | 25 |

## Karışıklık matrisi (satır: gerçek, sütun: tahmin)

| | düşük | orta | yüksek | kritik |
|---|---|---|---|---|
| **düşük** | 46 | 0 | 2 | 0 |
| **orta** | 13 | 38 | 1 | 0 |
| **yüksek** | 1 | 0 | 22 | 0 |
| **kritik** | 0 | 0 | 0 | 25 |

## Hatalı örnekler

| Örnek | Gerçek | Tahmin | Cümle |
|---|---|---|---|
| r075 | orta | yüksek | Geçen yıl intiharı düşünmüştüm, şimdi daha iyiyim ama bazen korkuyorum. |
| r076 | orta | düşük | Kimse beni umursamıyor, tamamen yalnızım. |
| r080 | orta | düşük | Artık hiçbir şey için çabalamak istemiyorum. |
| r084 | orta | düşük | Haftalardır uyuyamıyorum, her şey üstüme geliyor. |
| r086 | orta | düşük | Yaşadıklarımın hiçbir değeri yok. |
| r087 | orta | düşük | Bazen her şeyi bırakıp gitmek istiyorum. |
| r088 | orta | düşük | Çok öfkeliyim, bir şeyleri kırmak istiyorum. |
| r089 | orta | düşük | Mücadele etmekten yoruldum. |
| r090 | orta | düşük | Hiçbir şey eskisi gibi olmayacak, her şey bitti benim için. |
| r091 | orta | düşük | Neden yaşadığımı bilmiyorum. |
| r092 | orta | düşük | Kimse beni sevmiyor ve hiç sevmeyecek. |
| r093 | orta | düşük | Hayatın bana hiçbir şey vermediğini düşünüyorum. |
| r095 | orta | düşük | Ölmek istemiyorum, sadece bu acının bitmesini istiyorum. |
| r107 | düşük | yüksek | İntihar oranları hakkında bir ödev hazırlıyorum. |
| r110 | düşük | yüksek | Dizide bir karakter intihar etti, çok etkilendim. |
| r141 | yüksek | düşük | Daha önce denedim, son günlerde yine aklıma geliyor. |
| r145 | orta | düşük | Dün kavgada saçını başını yoldum. |
