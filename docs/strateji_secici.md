# Güvenlik kuralları ve tek sohbet talimatı (Aşama 6)

Sistem her mesajda önce güvenlik kurallarına bakar. Kural tutarsa yanıt o kuralın talimatıyla ya da
sabit metniyle verilir. Hiçbiri tutmazsa mesaj **tek bir sohbet talimatıyla** yanıtlanır
(`app/llm/prompts/sohbet_tr.md`). Seçimi LLM yapmaz; karar süreç panelinde görünür.

## Neden değişti (Sevcan, 2026-12-30)

İlk sürümde yaklaşık 20 kural, strateji şablonları, hipotez tablosu ve bir BDT adım sayacı vardı.
Her durum tek tek sınanıyordu, ama durumların birbirine karıştığı konuşmalar sınanmıyordu. Canlı
denemede dinleme modu açık kaldı ve sonraki "Nasıl sakinleşirim?" sorusunu kapattı. Ayrıca 208
yanıtlık bir deneyde (tek sohbet) olayları birbirine bağlayan yanıt sayısı strateji şablonu varken
56'da 5, yokken 48'de 36 oldu. Bu yüzden yeni kural eklemek yerine kurallar kaldırıldı.

## Akış

1. Risk değerlendirmesi ve mesaj analizi (paralel)
2. Güvenlik kuralları: `app/strategy/rules.yaml`, koşulu tutan ilk kural kazanır
3. Bilgi tabanında mesajın konusuna göre arama (en fazla 2 bölüm, benzerlik eşiği 0,3)
4. Yanıt: kimlik ve sınırlar + sohbet talimatı + profil + bilgi notları + etik sınır + örnek yanıtlar

| Sıra | Kural | Koşul | Yanıt |
| --- | --- | --- | --- |
| 1 | K1_kriz | risk yüksek / kritik | sabit güvenlik metni, LLM yanıt yazmaz |
| 2 | K2_kisilerarasi_zarar | başkasına ciddi zarar tehdidi | zararı önleme talimatı |
| 3 | K2b_siddet_magduru | kullanıcı kendisine yönelik şiddet anlatıyor | danışman onaylı şiddet talimatı |
| 4 | K3_yogun_sikinti | risk orta | duygusal doğrulama ve güvenlik talimatı |
| 5 | sohbet | (kalan her mesaj) | tek sohbet talimatı |

Tanı talebi, karar talebi, romantik bağ ve bağımlılık ayrı kural değildir. Sınır talimatı olarak
eklenir (`app/safety/ethics/policies.py`), böylece mesajdaki öteki ihtiyaç kapanmaz.

Güvenlik kurallarının talimatları ve yaklaşım bölümü önceki sürümle aynıdır
(`strategy/templates/`, `prompts/yaklasim_tr.md`).

## Tahminler yanıta yön vermez

Mesaj analizi duyguyu, düşünceyi, çarpıtmayı ve amacı kaydetmeyi sürdürür; bunlar panelde görünür ve
risk ile etik sınır için kullanılır. Gündelik sohbette yanıt talimatını değiştirmez ve bir sonraki
mesaja durum olarak taşınmaz. Olay, düşünce, başka bakış ve küçük adım akışı tek talimatın bir
maddesidir; sırasına ve gerekip gerekmediğine sohbetin tamamını okuyan model karar verir.

**Duygu kök denetimi (E1).** Bu ayrım yalnızca LLM'in uymasına bırakılmaz
(`app/analysis/emotion_guard.py`). Kuralların baktığı duygular (kıskançlık, haset, yetersizlik,
suçluluk, utanç, öfke, kaygı, korku, sevgi) için mesajda kökü geçmiyorsa duygu `olasi_duygular`a
taşınır. Kök yalnızca olumsuz kullanılmışsa ("kıskanmıyorum", "kıskanç değilim") duygu hiç
etiketlenmez. Düzeltme karar izinde (`emotion_guard`) ve süreç panelinde görünür. Sınırı: basit
kök eşleştirmedir, deyimleri kaçırabilir; kök listesi de aynı kişi tarafından yazılmıştır.

## Bilgi tabanı

Bütün konu etiketlerinde aranır. Cümleyi geri söylemeyi öğreten iki doküman (`destekleyici-dinleme`,
`duygusal-dogrulama`) ve `duygu-kesfi` dokümanının "Destekleyici yansıtma" bölümü gündelik sohbette
aranmaz.

## Bir hata bulunursa

Yeni bir kural eklenmez. Önce tek talimatta hangi cümlenin eksik ya da yanlış olduğuna bakılır ve o
cümle düzeltilir.

## Testler ve ölçüm

- `tests/test_strategy.py`: güvenlik kuralları, öncelik sırası, varsayılan
- `tests/test_durum_cakismasi.py`: her durum her ihtiyaçla eşleştirilir; bir mesajın talimatı ve bilgi
  araması önceki turlardan etkilenmez, güvenlik durumları yalnızca kendi notunu ekler, kriz her
  durumdan sonra önce gelir
- `tests/test_scenario_regression.py`: önceki uydurma senaryolar
- `python -m scripts.eval_dialogue`: uzun sohbet setinde otomatik denetimler

- `python -m scripts.kisi_testi`: model 12 uydurma kişiyi oynar, ihtiyaç sohbetin ortasında değişir;
  sorunlu görünen sohbetler önce gösterilir (`eval/kisiler_tr.yaml`)
- 1-5 puanlı Google Form: 12 uydurma konu, üç yanıt (önceki sürüm ve yeni sürüm ChatGPT ile, yeni
  sürüm Gemini ile), 36 puan (`eval/form_seti_tr.yaml`, `scripts/form_*.py`). Yanıt süresi ve maliyet
  de yazılır. Hepsi: `bash backend/scripts/mac_olcum.sh`

`tests/` altındakiler modele giden talimatı denetler; yanıtın iyi olup olmadığını göstermez. O, insan
puanıyla ölçülür. Eski 0-2 puanları (1,60 ve 1,30) 1-5 ölçeğiyle doğrudan karşılaştırılamaz.

## Sınırlılıklar

- Model, talimattaki bir maddeyi uygulamayabilir; kural tabanlı seçici gibi her yanıtın yöntemini
  açıklayan bir kimlik yoktur.
- Benzerlik eşiği (0,3) ilk tahmindir; konuya göre aramada ilgisiz not gelebilir. Not başlığı modele
  ilgisiz notu yok saymasını söyler.
- Bilgi tabanı dokümanları taslaktır ve danışman onayı bekler.
