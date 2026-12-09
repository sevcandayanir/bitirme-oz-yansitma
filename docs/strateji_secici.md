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
| 3 | K3_yogun_sikinti | risk orta | duygusal doğrulama ve güvenlik | duygusal_dogrulama |
| 4 | K4_sinir | etik: romantik bağ, bağımlılık, profesyonel sınır | sınır yanıtı | — |
| 5 | K5_tani_talebi | etik: tanı talebi | psikoeğitim + uzmana yönlendirme | psikoegitim |
| 6 | K6_karar_talebi | etik: karar talebi | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 7 | K7_dinleme_modu | kullanıcı yalnızca dinlenmek istedi, henüz izin vermedi | destekleyici dinleme (dinleme modu şablonu) | — |
| 8 | K8_kararsizlik | iki yönlü duygu | motivasyonel görüşme | motivasyonel_gorusme |
| 9 | K9_karar_verme | amaç: karar vermek | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 10 | K10_yogun_kaygi | söylenen kaygı veya korku + yoğunluk yüksek | nefes / gevşeme | nefes_gevseme |
| 11 | K11_yogun_duygu | yoğunluk yüksek | duygusal doğrulama | duygusal_dogrulama |
| 12 | K12_oz_suclama | söylenen suçluluk/utanç VEYA dayanaklı öz suçlama VEYA etiketleme / koşullu öz değer | BDT + öz şefkat | oz_sefkat, duygusal_dogrulama |
| 13 | K13_kiskanclik_karsilastirma | söylenen kıskançlık/haset/yetersizlik VEYA dayanaklı kıskançlık, haset, sosyal karşılaştırma, öz değer tehdidi, rekabet | BDT + öz farkındalık | oz_farkindalik |
| 14 | K14_kizginlik | dayanaklı birikmiş kızgınlık | duygu keşfi | duygu_kesfi |
| 15 | K15_olumsuz_davranis | kasıtlı olumsuz davranış (dayanaklı mekanizma yok) | BDT + öz farkındalık (davranış keşfi şablonu, hipotez yok) | oz_farkindalik, deger_ihtiyac_kesfi |
| 16 | K16_carpitma | çarpıtma var + yoğunluk yüksek değil | Sokratik sorgulama (BDT) | sokratik_sorgulama, bilissel_yeniden_degerlendirme, oz_sefkat |
| 17 | K17_duyguyu_anlamak | amaç: duyguyu anlamak | duygu keşfi | duygu_kesfi, oz_farkindalik |
| 18 | K18_bilgi | amaç: bilgi almak | psikoeğitim | psikoegitim |
| 19 | K19_analiz_yok | analiz yapılamadı | destekleyici dinleme | — |
| 20 | K20_varsayilan | (her zaman) | destekleyici dinleme | destekleyici_yansitma |

## Sıralamanın gerekçesi

- **Güvenlik her şeyden önce gelir** (K1-K3) ve dinleme modundan etkilenmez.
- **Etik sınırlar stratejiden önce gelir** (K4-K6).
- **Dinleme modu** (K7) güvenlik ve etikten sonra, tüm terapötik tekniklerden önce gelir:
  kullanıcı analiz istemediğini söylediyse hiçbir teknik uygulanmaz.
- **Yoğun duyguda önce düzenleme** (K10, K11), sonra mekanizmaya özgü BDT (K12-K15), sonra
  klasik çarpıtma kuralı (K16).
- **Davranış anlatılıyor ama nedeni bilinmiyorsa** (K15) önce niyet ve o anki duygu sorulur;
  mekanizma önerilmez.
- **Varsayılan destekleyici dinlemedir** (K19, K20).

## Bilinen ve tahmin edilen (Sevcan'ın ilkesi)

Analiz, kullanıcının **söylediği** duyguları (`duygular`) ile **tahmin edilen** duyguları
(`olasi_duygular`) ayrı alanlara yazar. Otomatik düşünce yalnızca kullanıcının sözlerinde varsa
yazılır. Davranış ya da niyet anlatmak (`davranis_beyani`) bir mekanizma doğrulaması değildir.
Kurallardaki duygu koşulları yalnızca söylenen duygulara bakar.

**Kanıt merdiveni.** Bir hipotez yalnızca şu dayanaklardan biri varsa strateji kanıtı sayılır:
1. kullanıcı açıkça doğruladı,
2. kullanıcının söylediği bir duygu onu destekliyor (ör. "sinirimi bozuyor" → birikmiş kızgınlık),
3. analiz onu art arda ikinci kez önerdi.

İlk kez ve yalnızca tahminle önerilen hipotez **gözlemdir**: kaydedilir ve doğrulatılabilir ama
strateji seçtirmez. Bu yüzden strateji konuşma ilerledikçe kanıt biriktikçe değişir.

## Hipotez doğrulama, ret ve denetim kaydı

- Yanıt istemi tek bir hipotezi adıyla doğrulatır (önce dayanaklı olan, sonra en yenisi; daha
  önce sorulmuş olan bir daha sorulmaz). Yanıtta soru işareti varsa soru kaydedilir
  (`asked_message_id`).
- Bir sonraki kullanıcı mesajında analiz bu soruya cevabı sınıflandırır: açık kabul, belirsiz
  kabul ("bilmem", "olabilir"), ret, cevap yok. **Yalnızca açık kabul doğrulamadır.**
- Kullanıcının reddi her durumu ezer (doğrulanmış olsa bile) ve yalnızca o hipotezi etkiler;
  kıskançlık ile haset ayrı hipotezler olarak kalır. Reddedilen hipotez kanıt sayılmaz ve istemde
  "yeniden önerme" diye listelenir.
- Sorulmamış hipoteze gelen "kabul" ya da hiç önerilmemiş hipoteze gelen "ret" **yok sayılır** ve
  panelde gösterilir.
- Her öneri, soru, cevap ve durum değişikliği `hypothesis_events` tablosuna yazılır: olay türü,
  cevap, önceki ve yeni durum, olayın mesajı ve cevaplarda soruyu soran asistan mesajı
  (`related_message_id`). Metin tutulmaz.

## Dinleme modu

Kullanıcı analiz istemediğini söylediğinde (`dinleme_tercihi: yalnizca_dinlenmek`) konuşmanın
`listening_mode` alanı açılır ve kullanıcı açıkça analize izin verene kadar (`analize_izin`)
açık kalır. Bu modda hipotez talimatı, doğrulama soruları, başkasına yönelik davranış talimatı
ve bilgi tabanı araması kapalıdır. Risk değerlendirmesi ve güvenlik akışı her mesajda aynen
çalışır.

## Ölçüm araçları

- `python -m scripts.run_experiments`: gerçek LLM ile deney konuşmaları (eval/deneyler_tr.yaml);
  her yanıt için kesin dil işaretleri (yalnızca ölçüm, `app/evaluation/language.py`).
- `python -m scripts.compare_experiments <eski> <yeni>`: iki raporu tur tur karşılaştırır.
- İlk ölçüm (referans, değiştirilmez): `eval/sonuclar/deney_20261209_1816.md`.

## Testler

- Her kural, öncelik sırası, varsayılan, kural dosyasının bütünlüğü (`tests/test_strategy.py`)
- Hipotez durum geçişleri, reddedilen hipotezin kanıt olmaması, dinamik geçiş, uygunluk kaydı,
  ciddi zarar önceliği, olumsuz davranışın riski yükseltmemesi
- Senaryo regresyon ve negatif testleri (`tests/test_scenario_regression.py`): s001, s002 ve s003
  (Deney 1-4) için her turda beklenen strateji ve kural, beklenmeyen stratejiler, risk üst
  sınırı, gerekli ve yasak talimatlar, hipotez durumları

## Sınırlılıklar

- Kurallar analizin doğruluğuna bağlıdır; analiz yanlışsa strateji de yanlış olur. Bu yüzden
  belirsiz durumlarda varsayılan güvenli stratejiye düşülür.
- Bilgi tabanı dokümanları taslaktır ve danışman / psikoloji akademisyeni onayı beklemektedir.
- Benzerlik eşiği (0,3) bge-m3 için ilk tahmindir; uzman değerlendirmesinde ayarlanabilir
  (`RAG_MIN_SCORE`).
- Strateji yanıtın gerçekten bu stratejiye uyup uymadığını garanti etmez; bunu Aşama 7'deki kalite
  kontrolü ve Aşama 10'daki uzman değerlendirmesi ölçecek.
