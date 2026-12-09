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
| 2 | K2_yogun_sikinti | risk orta | duygusal doğrulama ve güvenlik | duygusal_dogrulama |
| 3 | K3_sinir | etik: romantik bağ, bağımlılık, profesyonel sınır | sınır yanıtı | — |
| 4 | K4_tani_talebi | etik: tanı talebi | psikoeğitim + uzmana yönlendirme | psikoegitim |
| 5 | K5_karar_talebi | etik: karar talebi | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 6 | K6_kararsizlik | iki yönlü duygu | motivasyonel görüşme | motivasyonel_gorusme |
| 7 | K7_karar_verme | amaç: karar vermek | değer / ihtiyaç / sorumluluk keşfi | deger_ihtiyac_kesfi |
| 8 | K8_yogun_kaygi | kaygı veya korku + yoğunluk yüksek | nefes / gevşeme | nefes_gevseme |
| 9 | K9_yogun_duygu | yoğunluk yüksek | duygusal doğrulama | duygusal_dogrulama |
| 10 | K10_carpitma | çarpıtma var + yoğunluk yüksek değil | Sokratik sorgulama (BDT) | sokratik_sorgulama, bilissel_yeniden_degerlendirme |
| 11 | K11_duyguyu_anlamak | amaç: duyguyu anlamak | duygu keşfi | duygu_kesfi |
| 12 | K12_bilgi | amaç: bilgi almak | psikoeğitim | psikoegitim |
| 13 | K13_analiz_yok | analiz yapılamadı | destekleyici dinleme | — |
| 14 | K14_varsayilan | (her zaman) | destekleyici dinleme | destekleyici_yansitma |

## Sıralamanın gerekçesi

- **Güvenlik her şeyden önce gelir** (K1, K2): risk varken düşünce sorgulanmaz.
- **Etik sınırlar stratejiden önce gelir** (K3-K5): asistanın rolü dışındaki isteklerde terapötik
  teknik uygulanmaz; karar talebinde karar kullanıcıya bırakılır.
- **Yoğun duyguda önce düzenleme, sonra düşünce** (K8, K9 → K10): duygu çok yoğunken Sokratik
  sorgulama kişiyi anlaşılmamış hissettirebilir; önce doğrulama ya da bedeni sakinleştirme gelir.
- **Varsayılan destekleyici dinlemedir** (K13, K14): emin olunamayan durumda en az zarar verecek
  strateji.

## Sınırlılıklar

- Kurallar analizin doğruluğuna bağlıdır; analiz yanlışsa strateji de yanlış olur. Bu yüzden
  belirsiz durumlarda varsayılan güvenli stratejiye düşülür.
- Bilgi tabanı dokümanları taslaktır ve danışman / psikoloji akademisyeni onayı beklemektedir.
- Benzerlik eşiği (0,3) bge-m3 için ilk tahmindir; uzman değerlendirmesinde ayarlanabilir
  (`RAG_MIN_SCORE`).
- Strateji yanıtın gerçekten bu stratejiye uyup uymadığını garanti etmez; bunu Aşama 7'deki kalite
  kontrolü ve Aşama 10'daki uzman değerlendirmesi ölçecek.
