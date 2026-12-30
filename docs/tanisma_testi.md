# Tanışma soruları ve okunur profil

Kayıttan sonra beş kısa bölüm hâlinde açılır. Amaç kişiyi tanımaktır, ölçmek değil: puan, kişilik
tipi ya da tanı üretilmez. Sorular bu proje için yazıldı, yayımlanmış bir ölçekten madde alınmadı.
Geçerliği ölçülmüş bir araç değildir ve raporda öyle sunulmamalıdır.

(yeni) işaretli beş soru 30 Aralık 2026'da eklendi, diğerleri önceki profil formundan geldi.

## Sorular

1. **Buraya gelişin**
   - Seni buraya ne getirdi? (yazarak)
   - Buradan ne ummak istersin? (yazarak)
2. **Şu sıralar hayatın**
   - Son dönemde yaşadığın önemli bir olay var mı? (yazarak)
   - Yaşam koşulların nasıl? (yazarak)
3. **Temel bilgilerin**
   - Yaş aralığın: 18-24 / 25-34 / 35-44 / 45-54 / 55-64 / 65+
   - Medeni durumun (yazarak)
   - Eğitimin ya da mesleğin (yazarak)
4. **Günlük hâlin**
   - (yeni) Zor bir günün sonunda ilk ne yapmak istersin? Biraz yalnız kalmak / Biriyle konuşmak /
     Kafamı dağıtacak bir şey yapmak / Dışarı çıkmak, hareket etmek
   - (yeni) Aklına bir şey takıldığında genelde ne yaparsın? Uzun uzun düşünürüm / Hemen çözmeye
     çalışırım / Bir süre kenara koyarım / Birine danışırım
   - (yeni) Karar verirken en çok neye güvenirsin? Artıları ve eksileri tartmaya / İçimden gelen
     sese / Yakınlarımın fikrine / Zamana bırakmaya
   - (yeni) Duygularını anlatmak sana nasıl gelir? Kolay gelir / Konuya göre değişir / Zor gelir /
     Yazınca daha kolay gelir
5. **Konuşurken**
   - (yeni) Sana bir şey anlatılırken hangisini seversin? Kısa ve net olmasını / Örneklerle
     anlatılmasını / Ayrıntılı olmasını
   - Konuşurken sana ne daha iyi gelir? Düşündüren sorular / Fark etmez
   - Hayatında zor anlarda güvendiğin biri var mı? Evet / Hayır / Emin değilim

## Okunur profil

Yanıtlar bitince kişi kendi profilini okur. Metni model değil kod kurar
(`backend/app/users/profile_text.py`), bu yüzden kişinin söylemediği bir şey eklenemez. Yazılı
yanıtlar tırnak içinde aynen, seçmeli yanıtlar hazır birer cümle olarak görünür.

Uydurma bir kişiyle örnek:

> **Buraya gelişin**
> Seni buraya getiren: “Sınav döneminde kendimi başkalarıyla kıyaslıyorum”
> Buradan beklentin: “Kendime daha az yüklenmek”
>
> **Şu sıralar hayatın**
> Yakın dönemde yaşadığın bir olay (30 Aralık 2026 tarihinde yazdın): “Başka bir şehre taşındım”
> Yaşam koşulların: “İki arkadaşımla evde kalıyorum”
>
> **Temel bilgilerin**
> 18-24 yaş aralığındasın.
> Eğitimin ya da mesleğin: “Mimarlık öğrencisi”
>
> **Günlük hâlin**
> Zor bir günün sonunda önce biraz yalnız kalmak istersin.
> Aklına bir şey takıldığında uzun uzun düşünürsün.
> Duygularını yazınca daha kolay anlatıyorsun.
>
> **Konuşurken**
> Bir şey anlatılırken örnek verilmesini seversin.
> Zor anlarda güvendiğin biri var.

## Kişinin kontrolü

- Her soru, her bölüm ve tamamı atlanabilir.
- Profil her zaman Profilim'de görünür; her bölüm ayrı ayrı düzeltilir ya da boşaltılır.
- "Profil bilgilerimi sil" ve "Hesabımı sil" bütün yanıtları siler.

## Bot bu bilgileri nasıl kullanır

Dolu yanıtlar yanıt modeline kısa satırlar hâlinde gider. Modele ayrıca şunlar söylenir:

- Bunlardan tanı ya da kesin yargı çıkarma, her yanıtta tekrar etme.
- Hassas bilgileri kişi o konuyu açmadıkça gündeme getirme.
- Yakın dönem olayının kaç gün önce yazıldığı bilinir; hâlâ sürdüğünü varsayma.
- Seçmeli yanıtlar genel tercihtir; kişi sohbette farklı bir şey söylerse o esas alınır.

Yanıtlara bağlı yeni bir sohbet kuralı yoktur. Kriz akışı ve risk değerlendirmesi profili kullanmaz.
