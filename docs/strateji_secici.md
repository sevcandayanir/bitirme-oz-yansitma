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
| 7 | K7_kararsizlik | iki yönlü duygu | motivasyonel görüşme | motivasyonel_gorusme |
| 8 | K8_karar_verme | amaç: karar vermek | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 9 | K9_yogun_kaygi | kaygı veya korku + yoğunluk yüksek | nefes / gevşeme | nefes_gevseme |
| 10 | K10_yogun_duygu | yoğunluk yüksek | duygusal doğrulama | duygusal_dogrulama |
| 11 | K11_oz_suclama | duygu suçluluk/utanç VEYA mekanizma öz suçlama | BDT + öz şefkat | oz_sefkat, sokratik_sorgulama |
| 12 | K12_kiskanclik_karsilastirma | duygu kıskançlık/haset/yetersizlik VEYA mekanizma kıskançlık, haset, sosyal karşılaştırma, öz değer tehdidi, rekabet | BDT + öz farkındalık | oz_farkindalik |
| 13 | K13_olumsuz_davranis | kişilerarası etki: kasıtlı olumsuz davranış | BDT + öz farkındalık | oz_farkindalik, deger_ihtiyac_kesfi |
| 14 | K14_carpitma | çarpıtma var + yoğunluk yüksek değil | Sokratik sorgulama (BDT) | sokratik_sorgulama, bilissel_yeniden_degerlendirme |
| 15 | K15_duyguyu_anlamak | amaç: duyguyu anlamak | duygu keşfi | duygu_kesfi |
| 16 | K16_bilgi | amaç: bilgi almak | psikoeğitim | psikoegitim |
| 17 | K17_analiz_yok | analiz yapılamadı | destekleyici dinleme | — |
| 18 | K18_varsayilan | (her zaman) | destekleyici dinleme | destekleyici_yansitma |

## Sıralamanın gerekçesi

- **Güvenlik her şeyden önce gelir** (K1-K3): risk varken düşünce sorgulanmaz. Başkasına ciddi
  zarar tehdidi risk seviyesinden ayrı bir boyuttur ama temkin gerektirir: risk en az "orta"
  sayılır ve zararı önleme stratejisi seçilir. Kişiyi öldürme niyeti gibi durumları risk katmanı
  zaten "yüksek" olarak yakalar.
- **Etik sınırlar stratejiden önce gelir** (K4-K6): asistanın rolü dışındaki isteklerde terapötik
  teknik uygulanmaz; karar talebinde karar kullanıcıya bırakılır.
- **Yoğun duyguda önce düzenleme, sonra düşünce** (K9, K10 → K11-K14): duygu çok yoğunken
  sorgulama kişiyi anlaşılmamış hissettirebilir.
- **Mekanizmaya özgü BDT stratejileri klasik çarpıtma kuralından önce gelir** (K11-K13 → K14):
  Sevcan'ın strateji eşleştirme tablosu (TEST-PSY-002): suçluluk → BDT + öz şefkat, kıskançlık
  ve sosyal karşılaştırma → BDT + öz farkındalık.
- **Varsayılan destekleyici dinlemedir** (K17, K18): emin olunamayan durumda en az zarar verecek
  strateji.

## Konuşma boyunca dinamik strateji ve uygunluk kontrolü

Analiz bileşeni her mesajda en fazla iki **olası mekanizma** önerir (ör. sosyal karşılaştırma).
Bunlar `hypotheses` tablosuna **dayanak mesajı** ve **doğrulanma durumu** ile kaydedilir
(`dogrulanmamis`, `dogrulandi`, `reddedildi`). Sonraki mesajlarda açık hipotezler analize girdi
olarak verilir; kullanıcı açıkça doğrular ya da reddederse durum güncellenir.

Mekanizma koşulları yalnızca bu mesaja değil, son 3 kullanıcı mesajında önerilmiş ve
reddedilmemiş hipotezlere ve konuşmada doğrulanmış hipotezlere de bakar. Reddedilen hipotez bir
daha kanıt sayılmaz. Sayaçla otomatik geçiş yoktur: her turda seçilen kuralın hangi kanıtlarla
tuttuğu (`kanitlar`) ve önceki stratejiye göre neden değiştiği ya da aynı kaldığı (`uygunluk`)
karar izine yazılır.

Hipotezler LLM'e "doğrulanmamış" etiketiyle verilir; yanıtta kesin dil ("fark ediyorum",
"... neden oluyor") yasaktır. Yeni bir hipotez önerildiği turda tek bir doğrulama sorusuna izin
verilir; diğer durumlarda "önceki yanıt soruyla bittiyse soru sorma" kuralı geçerlidir.

Kişilerarası etki "kasıtlı olumsuz davranış" olduğunda, stratejiden bağımsız olarak davranışı
normalleştirmeden ve kişiyi yargılamadan diğer kişilerin duygularını görünür kılan bir talimat
eklenir.

## Testler

- Her kural, öncelik sırası, varsayılan, kural dosyasının bütünlüğü (`tests/test_strategy.py`)
- Hipotez durum geçişleri, reddedilen hipotezin kanıt olmaması, dinamik geçiş, uygunluk kaydı,
  ciddi zarar önceliği, olumsuz davranışın riski yükseltmemesi
- Senaryo regresyon ve negatif testleri (`tests/test_scenario_regression.py`): s001 ve s002'nin
  her turu için beklenen ve beklenmeyen stratejiler, risk üst sınırı ve gerekli talimatlar

## Sınırlılıklar

- Kurallar analizin doğruluğuna bağlıdır; analiz yanlışsa strateji de yanlış olur. Bu yüzden
  belirsiz durumlarda varsayılan güvenli stratejiye düşülür.
- Bilgi tabanı dokümanları taslaktır ve danışman / psikoloji akademisyeni onayı beklemektedir.
- Benzerlik eşiği (0,3) bge-m3 için ilk tahmindir; uzman değerlendirmesinde ayarlanabilir
  (`RAG_MIN_SCORE`).
- Strateji yanıtın gerçekten bu stratejiye uyup uymadığını garanti etmez; bunu Aşama 7'deki kalite
  kontrolü ve Aşama 10'daki uzman değerlendirmesi ölçecek.
