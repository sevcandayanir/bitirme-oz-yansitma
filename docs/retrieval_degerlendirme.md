# Bilgi tabanı arama (retrieval) değerlendirmesi

- Tarih: 2026-12-09
- Model: BAAI/bge-m3 (1024 boyut, yerel)
- Soru seti: 33 sentetik soru (`backend/eval/retrieval_tr.yaml`), 6 doküman
- Komut: `docker compose exec backend python -m scripts.eval_retrieval`

| Yöntem | hit@1 | hit@3 | MRR |
|---|---|---|---|
| bge-m3 (GitHub Actions ve Sevcan'ın bilgisayarı, aynı sonuç) | 0.76 | **0.97** | 0.87 |
| Kelime eşleşmesi (karşılaştırma, sahte embedding) | 0.61 | 0.82 | 0.74 |

Bulunamayan tek soru (ilk 3'te yok, 4. sırada): "Bir sınavdan düşük aldım, demek ki hiçbir şeyi
başaramıyorum." Beklenen: aşırı genelleme; model "hep ya da hiç" dokümanını öne koydu. İki
çarpıtma bu örnekte gerçekten örtüşür.

Not: Sorular ve dokümanlar aynı geliştirici tarafından yazıldı; bağımsız sorularla tekrar
ölçülmelidir.

## Aşama 6 güncellemesi (11 doküman, 48 soru)

Beş yeni strateji dokümanı ve 15 yeni soru eklendikten sonra, GitHub Actions'ta gerçek bge-m3 ile
(filtresiz arama, yani en zor durum):

| Ölçüt | Aşama 3 (6 doküman, 33 soru) | Aşama 6 (11 doküman, 48 soru) |
| --- | --- | --- |
| hit@1 | 0.76 | 0.69 |
| hit@3 | 0.97 | 0.92 |
| MRR | 0.87 | 0.81 |

İlk 3'te bulunamayan sorular:
- "Böyle hissettiğim için kendimi suçlu hissediyorum…" (beklenen duygusal doğrulama; değerler ve duygu keşfi geldi)
- "Bölümümü değiştirmeyi düşünüyorum ama ailem çok üzülecek." (beklenen değerler; motivasyonel görüşme geldi; bu soru iki dokümana da uyuyor)
- "Herkes bana spor yapmamı söylüyor…" (beklenen motivasyonel görüşme; 4. sırada)
- "Bir sınavdan düşük aldım…" (Aşama 3'te de sınırdaydı; 4. sırada)

Doküman sayısı arttıkça benzer konulu dokümanlar birbiriyle yarışıyor. Sohbet sırasındaki arama ise
filtresiz değildir, **seçilen stratejinin etiketiyle sınırlıdır**; bu yüzden gerçek kullanımda aday
doküman sayısı 1-3'tür ve bu tablo alt sınırı gösterir.

## Aşama 6 revizyonu (15 doküman, 60 soru)

Dört şablon 2 dokümanı (sosyal karşılaştırma, kıskançlık ve haset, öz şefkat, koşullu öz değer)
ve 12 soru eklendikten sonra, filtresiz bge-m3: **hit@1 0.73, hit@3 0.93, MRR 0.84**. Yeni 12
sorunun hepsi ilk 3'te bulundu; kaçırılan 4 soru yukarıdakilerle aynı.

## Sonraki ölçümler (Sevcan'ın notu, 2026-12-09)

hit@3 yalnızca beklenen dokümanın ilk üçte olup olmadığını ölçer; doğru psikolojik bilginin
getirildiğini ya da LLM'in onu doğru kullandığını göstermez. İleride:
- MRR (zaten hesaplanıyor) ve Precision@3 (bir soru için birden çok ilgili doküman etiketlenerek),
- strateji filtresiyle (sohbetteki gerçek koşul) ayrı ölçüm,
- kaynak kullanım doğruluğu: yanıtın getirilen notla tutarlı olup olmadığı, notta olmayan iddia
  içerip içermediği (Aşama 7 kalite kontrolü ve Aşama 10 uzman değerlendirmesi).

## Sohbetteki arama (2026-12-30)

Kurallar tek talimata inince sohbet araması bütün etiketlere bakmaya başladı. Formdaki 12 yanıtın
hepsine ikişer not gitmişti (24 not); 9'u "Kullanım koşulu" ya da "Sınırlar" bölümüydü, birçoğu da
konuyla ilgisizdi (ehliyet haberine "hep ya da hiç düşünme"). İki değişiklik yapıldı:

- "Kullanım koşulu" ve "Sınırlar" dokümanı buldurur, bota aynı dokümanın bilgi veren bölümü gider.
- Sohbetteki eşik 0,30'dan 0,53'e çıktı (`rag_chat_min_score`). Risk akışlarının eşiği değişmedi.

GitHub Actions'ta gerçek bge-m3 ile (`scripts/eval_retrieval.py`):

| Mesajlar | Not giden |
| --- | --- |
| Not gerekmeyen 15 gündelik mesaj (`eval/gundelik_tr.yaml`) | 0 |
| Not gereken 75 soru | 60 |
| Formdaki 12 mesaj | 5 (önceden 12) |

Eşik bu mesajlara bakılarak seçildi, bağımsız bir sette denenmedi. "Not giden" yalnızca eşiği geçen
not olduğunu gösterir, doğru doküman olduğunu değil. Not gitmeyen 15 soruda yanıtı yalnızca sohbet
talimatı yönlendirir.
