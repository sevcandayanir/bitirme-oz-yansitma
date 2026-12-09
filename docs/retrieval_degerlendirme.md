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
