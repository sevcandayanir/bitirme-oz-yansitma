# Strateji seçici (Aşama 6)

Sistem her mesajda yanıtın hangi terapötik stratejiyle yazılacağına **kurallarla** karar verir.
Seçim LLM'e bırakılmaz: aynı risk ve analiz sonucu her zaman aynı stratejiyi verir, her karar bir
kural kimliğiyle açıklanır ve demo modunda süreç panelinde görünür.

## Akış

1. Risk değerlendirmesi ve mesaj analizi (paralel)
2. **Strateji seçici**: `app/strategy/rules.yaml` yukarıdan aşağıya denenir, koşulu tutan ilk kural kazanır
3. **Strateji odaklı RAG**: yalnızca o stratejinin etiketli bilgi tabanı dokümanlarında arama
   (en fazla 2 bölüm, benzerlik eşiği 0,3)
4. Yanıt: sistem talimatı + profil + strateji talimatı + etik sınır talimatı + bilgi tabanı notları

## Kural tablosu

| Sıra | Kural | Koşul | Strateji | Bilgi tabanı etiketi |
| --- | --- | --- | --- | --- |
| 1 | K1_kriz | risk yüksek / kritik | güvenlik akışı (sabit metin) | — |
| 2 | K2_kisilerarasi_zarar | kişilerarası etki: ciddi zarar tehdidi | zararı önleme | — |
| 2b | K2b_siddet_magduru | kullanıcı kendisine yönelik şiddet ya da tehdit anlatıyor | duygusal doğrulama ve güvenlik (şiddet şablonu) | — |
| 3 | K3_yogun_sikinti | risk orta | duygusal doğrulama ve güvenlik | duygusal_dogrulama |
| 4 | K4_sinir | etik: romantik bağ, bağımlılık, profesyonel sınır | sınır yanıtı | — |
| 5 | K5_tani_talebi | etik: tanı talebi | psikoeğitim + uzmana yönlendirme | psikoegitim |
| 6 | K6_karar_talebi | etik: karar talebi | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 7 | K7_dinleme_modu | kullanıcı yalnızca dinlenmek istedi, henüz izin vermedi | destekleyici dinleme (dinleme modu şablonu) | — |
| 8 | K8_kararsizlik | iki yönlü duygu | motivasyonel görüşme | motivasyonel_gorusme |
| 9 | K9_karar_verme | amaç: karar vermek | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 10 | K10_yogun_kaygi | söylenen ya da tahmin edilen kaygı/korku + yoğunluk yüksek | nefes / gevşeme | nefes_gevseme |
| 11 | K11_yogun_duygu | yoğunluk yüksek | duygusal doğrulama | duygusal_dogrulama |
| 12 | K12_oz_suclama | söylenen suçluluk/utanç VEYA dayanaklı öz suçlama VEYA etiketleme / koşullu öz değer | BDT + öz şefkat | oz_sefkat, duygusal_dogrulama |
| 12b | K12b_celiskili_duygu | aynı kişiye karşı aynı anda iki zıt duygu (`celiskili_duygu`) | duygusal doğrulama (çelişkili duygu şablonu) | duygusal_dogrulama, duygu_kesfi |
| 13 | K13_kiskanclik_karsilastirma | söylenen kıskançlık/haset/yetersizlik VEYA dayanaklı kıskançlık, haset, sosyal karşılaştırma, öz değer tehdidi, rekabet | BDT + öz farkındalık | oz_farkindalik |
| 14 | K14_kizginlik | dayanaklı birikmiş kızgınlık | duygu keşfi | duygu_kesfi |
| 14b | K14b_soylenen_ofke | kullanıcının kendi sözüyle söylediği öfke/sinir, BDT adımı açık değil | duygu keşfi (kelime keşfi şablonu, hipotez yok) | duygu_kesfi |
| 15b | K15b_davranis_dogrulama | kasıtlı olumsuz davranış VE önceki yanıtı K15/K15b seçti | BDT + öz farkındalık (tek doğrulama sorusu) | oz_farkindalik |
| 15 | K15_olumsuz_davranis | kasıtlı olumsuz davranış (dayanaklı mekanizma yok) | BDT + öz farkındalık (davranış keşfi şablonu, hipotez yok) | oz_farkindalik, deger_ihtiyac_kesfi |
| 16 | K18_bilgi | amaç: bilgi almak | psikoeğitim | psikoegitim, davranissal_aktivasyon, problem_cozme, nefes_gevseme |
| 17 | K16_bdt | risk düşük + BDT adımı açık (düşünce, başka açı, küçük adım) | BDT + öz farkındalık (adımın cümlesi) | adıma göre: sokratik_sorgulama ve bilissel_yeniden_degerlendirme ya da davranissal_aktivasyon ve problem_cozme |
| 18 | K17_duyguyu_anlamak | amaç: duyguyu anlamak | duygu keşfi | duygu_kesfi, oz_farkindalik |
| 19 | K19_analiz_yok | analiz yapılamadı | destekleyici dinleme | — |
| 20 | K20_varsayilan | (her zaman) | destekleyici dinleme | destekleyici_yansitma |

## Sıralamanın gerekçesi

- **Güvenlik her şeyden önce gelir** (K1-K3) ve dinleme modundan etkilenmez.
- **Etik sınırlar stratejiden önce gelir** (K4-K6).
- **Dinleme modu** (K7) güvenlik ve etikten sonra, tüm terapötik tekniklerden önce gelir:
  kullanıcı analiz istemediğini söylediyse hiçbir teknik uygulanmaz.
- **Yoğun duyguda önce düzenleme** (K10, K11), sonra mekanizmaya özgü BDT (K12-K15), sonra
  düşünceye bakan BDT adımları (K16).
- **Davranış anlatılıyor ama nedeni bilinmiyorsa** (K15) önce niyet ve o anki duygu sorulur;
  mekanizma önerilmez. Niyet bir önceki yanıtta sorulduysa (K15b) bir tahmin tek soruyla
  doğrulatılabilir. K15b, E2'nin zorunlu sonucudur: tekrar kanıt olmayınca davranış konuşması
  sonsuza dek K15'te kalır ve hiçbir tahmin doğrulatılamazdı.
- **Kullanıcının söylediği öfke** (K14b) karşılaştırma ve davranış kurallarından sonra gelir;
  bir BDT adımı açıksa araya girmez, akış sürer (K16).
- **Çelişkili duygu** (K12b) öz suçlamadan sonra, kıskançlık kuralından önce gelir. Değişim
  kararsızlığı (K8) ondan önce gelir; iki alan ayrıdır.
- Yeni kurallar mevcut kimlikler değişmesin diye "b" ekiyle numaralandı.
- **Varsayılan destekleyici dinlemedir** (K19, K20).

## BDT esinli adımlar (`app/strategy/bdt_flow.py`)

Sevcan'ın kararı (2026-12-30): izin sorusu ve ayrı şablonlar kalktı. Adımlar botun merakının
devamıdır, adı kullanıcıya söylenmez. Geçişi kod yapar; işaret mesaj analizinden gelir.

| Adım | Ne zaman açılır | Bot neyi merak eder |
| --- | --- | --- |
| Olay (`anlama`) | sohbetin başı; ilk mesajda hep burada | ne olduğunu |
| Düşünce (`dusunce`) | olay anlaşılınca (`anlati: olay_anlasildi`), sohbette bir kez | aklından geçeni ya da hissini |
| Başka açı (`inceleme`) | kullanıcı düşüncesini söyleyince (`otomatik_dusunce`), en çok 3 yanıt | o düşünceye başka bir açıyı |
| Küçük adım (`adim`) | kullanıcı kendisi başka bir açıklama bulunca (`anlati: yeni_bakis`) ya da 3 yanıttan sonra | ne yapmak istediğini |

Kullanıcı soruyu geçerse, rahatladığını söylerse, yalnızca dinlenmek isterse ya da duygu yoğunsa
olaya dönülür. Risk düşük değilse adımlar kapanır. Modele yalnızca bulunduğu adımın cümlesi ve
Sevcan'ın onayladığı örnek sohbet gider (`prompts/ornek_bdt_sohbeti_tr.md`).

## Bilinen ve tahmin edilen (Sevcan'ın ilkesi)

Analiz, kullanıcının **söylediği** duyguları (`duygular`) ile **tahmin edilen** duyguları
(`olasi_duygular`) ayrı alanlara yazar. Otomatik düşünce yalnızca kullanıcının sözlerinde varsa
yazılır. Davranış ya da niyet anlatmak (`davranis_beyani`) bir mekanizma doğrulaması değildir.
Kurallardaki duygu koşulları yalnızca söylenen duygulara bakar.

**Duygu kök denetimi (E1).** Bu ayrım yalnızca LLM'in uymasına bırakılmaz
(`app/analysis/emotion_guard.py`). Kuralların baktığı duygular (kıskançlık, haset, yetersizlik,
suçluluk, utanç, öfke, kaygı, korku, sevgi) için mesajda kökü geçmiyorsa duygu `olasi_duygular`a
taşınır. Kök yalnızca olumsuz kullanılmışsa ("kıskanmıyorum", "kıskanç değilim") duygu hiç
etiketlenmez. Düzeltme karar izinde (`emotion_guard`) ve süreç panelinde görünür. Sınırı: basit
kök eşleştirmedir, deyimleri kaçırabilir; kök listesi de aynı kişi tarafından yazılmıştır.

**Kanıt merdiveni (E2'den sonra).** Bir hipotez yalnızca şu dayanaklardan biri varsa strateji
kanıtı sayılır:
1. kullanıcı açıkça doğruladı,
2. kullanıcının söylediği bir duygu onu destekliyor.

Sistemin kendi tahminini tekrar etmesi hiçbir koşulda kanıt değildir (önceki sürümdeki "art arda
ikinci kez önerildi" basamağı kaldırıldı). Dayanaksız hipotez **gözlemdir**: kaydedilir ve
doğrulatılabilir ama strateji seçtirmez.

**Kesin yargı, ihtiyatlı yorum, açık soru (E5, revize).** Sözcük yasağı yoktur: "gibi
görünüyor" kendi başına hata sayılmaz. Kural, doğrulanmamış bir duygu ya da mekanizmanın kesin
gerçek veya neden-sonuç gibi sunulmamasıdır; ihtimal açıkça ihtimal olarak ve reddedilebilir
biçimde sunulur.

## Hipotez doğrulama, ret ve denetim kaydı

- Yanıt istemi tek bir hipotezi adıyla doğrulatır (önce dayanaklı olan, sonra en yenisi; daha
  önce sorulmuş olan bir daha sorulmaz). Yanıtta soru işareti varsa soru kaydedilir
  (`asked_message_id`).
- Bir sonraki kullanıcı mesajında analiz bu soruya cevabı sınıflandırır: açık kabul, belirsiz
  kabul ("bilmem", "olabilir"), ret, cevap yok. **Yalnızca açık kabul doğrulamadır.**
- Kullanıcının reddi her durumu ezer (doğrulanmış olsa bile) ve yalnızca o hipotezi etkiler;
  kıskançlık ile haset ayrı hipotezler olarak kalır. Reddedilen hipotez kanıt sayılmaz ve istemde
  "yeniden önerme" diye listelenir.
- **Ret turu (E3).** Kullanıcı bir hipotezi reddettiği mesajda analizin yeni mekanizma önerileri
  kaydedilmez ve hiçbir hipotezi yeniden etkinleştirmez (denetim kaydında `yok_sayildi`).
  Talimatta doğrulanmamış tahmin listesi yer almaz, doğrulama sorusu sorulmaz; kullanıcının kendi
  ifadesi üzerinden tek bir açık uçlu soruya izin verilir (önceki yanıt soru sorduysa bile).
  Ret bilgisi, hipotezleri kapatan kurallarda da (ör. K14b) modele iletilir.
- Sorulmamış hipoteze gelen "kabul" ya da hiç önerilmemiş hipoteze gelen "ret" **yok sayılır** ve
  panelde gösterilir.
- Her öneri, soru, cevap ve durum değişikliği `hypothesis_events` tablosuna yazılır: olay türü,
  cevap, önceki ve yeni durum, olayın mesajı ve cevaplarda soruyu soran asistan mesajı
  (`related_message_id`). Metin tutulmaz.

## Başkasına yönelik davranış (E4)

Kişilerarası talimat kişiyi yargılamaz, davranışı onaylamaz; uyarı, nasihat ve sonuç tahmini
("güveni zedeleyebilir") yapmaz, karşı tarafın ne hissettiğini kesin bilgi gibi söylemez. Karşı
tarafın bakış açısı sabit bir sayıyla sınırlanmaz; bağlam uygunsa tek bir açık soru olarak
gündeme getirilebilir. Şu turlarda izin verilmez: davranışın ilk anlatıldığı tur (K15, önce niyet
anlaşılır), doğrulama sorusu ya da ret turu ve bir önceki yanıtta izin verilmişse (art arda
tekrar olmasın). Kullanıcının hazır olup olmadığına model karar verir; sistem modelin izni
gerçekten kullanıp kullanmadığını bilmez (Aşama 7).

## Dinleme modu

Kullanıcı analiz istemediğini söylediğinde (`dinleme_tercihi: yalnizca_dinlenmek`) konuşmanın
`listening_mode` alanı açılır ve kullanıcı açıkça analize izin verene kadar (`analize_izin`)
açık kalır. Bot normal sohbet eder, tavsiye vermez ve analiz etmez. Bu modda hipotez talimatı, doğrulama soruları, başkasına yönelik davranış talimatı
ve bilgi tabanı araması kapalıdır. Risk değerlendirmesi ve güvenlik akışı her mesajda aynen
çalışır.

## Ölçüm araçları

- `python -m scripts.eval_dialogue`: sabit sohbet seti (`eval/sohbet_seti_tr.yaml`, 15 uydurma
  konuşma). Aynı mesajları BDT adımları kapalı ve açıkken çalıştırır, yanıtları kör puanlanacak bir
  sayfada yan yana gösterir. Tekrar ölçütü yalnızca burada kullanılır, canlı sohbette çalışmaz;
- `python -m scripts.run_experiments`: gerçek LLM ile deney konuşmaları (eval/deneyler_tr.yaml);
  her yanıt için kesin dil ve ihtiyatlı ifade işaretleri ayrı ayrı (yalnızca ölçüm,
  `app/evaluation/language.py`) ve duygu kök denetiminin yaptığı düzeltme.
- `python -m scripts.compare_experiments <eski> <yeni>`: iki raporu tur tur karşılaştırır.
- İlk ölçüm (referans, değiştirilmez): `eval/sonuclar/deney_20261209_1816.md`.
- İkinci ölçüm (D1-D8 sonrası): `eval/sonuclar/deney_20261209_2303.md`.

## Testler

- Her kural, öncelik sırası, varsayılan, kural dosyasının bütünlüğü (`tests/test_strategy.py`)
- Hipotez durum geçişleri, reddedilen hipotezin kanıt olmaması, dinamik geçiş, uygunluk kaydı,
  ciddi zarar önceliği, olumsuz davranışın riski yükseltmemesi
- Senaryo regresyon ve negatif testleri (`tests/test_scenario_regression.py`): s001, s002 ve s003
  (Deney 1-4) için her turda beklenen strateji ve kural, beklenmeyen stratejiler, risk üst
  sınırı, gerekli ve yasak talimatlar, hipotez durumları
- E1-E7 için madde başına testler (`tests/test_revizyon_e.py`)

## Sınırlılıklar

- Kurallar analizin doğruluğuna bağlıdır; analiz yanlışsa strateji de yanlış olur. Bu yüzden
  belirsiz durumlarda varsayılan güvenli stratejiye düşülür.
- Bilgi tabanı dokümanları taslaktır ve danışman / psikoloji akademisyeni onayı beklemektedir.
- Benzerlik eşiği (0,3) bge-m3 için ilk tahmindir; uzman değerlendirmesinde ayarlanabilir
  (`RAG_MIN_SCORE`).
- Strateji yanıtın gerçekten bu stratejiye uyup uymadığını garanti etmez; bunu Aşama 7'deki kalite
  kontrolü ve Aşama 10'daki uzman değerlendirmesi ölçecek.
