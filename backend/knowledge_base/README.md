# Psikoloji bilgi tabanı

RAG sisteminin kullandığı kontrollü bilgi kaynağıdır. Her doküman, üst kısmında YAML meta
verisi bulunan kısa bir Markdown dosyasıdır. İçe aktarma: `python -m scripts.ingest_kb`.

## Kurallar
- İçerik kaynak gösterilerek **kendi cümlelerimizle** yazılır. Kitap veya makale metni kopyalanmaz.
- Tanı koyan, tedavi öneren veya ilaçtan söz eden içerik eklenmez.
- Her doküman tek bir kavramı anlatır ve 300–700 kelime arasında kalır.
- `durum: taslak` olan dokümanlar danışman veya bir psikoloji akademisyeni tarafından gözden
  geçirildiğinde `gozden_gecirildi` yapılır ve `gozden_geciren` doldurulur.
- `## ` ile başlayan her bölüm ayrı bir parça (chunk) olarak aranır; bölümler kendi başına
  anlaşılır olmalıdır.

## Meta veri alanları

| Alan | Zorunlu | Açıklama |
| --- | --- | --- |
| `id` | evet | Benzersiz, küçük harf ve tire (dosya adıyla aynı) |
| `baslik` | evet | Dokümanın başlığı |
| `konu` | evet | `bilissel_carpitma`, `teknik`, `psikoegitim`, `duygu` |
| `alt_tur` | hayır | Örn. `asiri_genelleme` |
| `stratejiler` | evet | Bu bilginin işe yaradığı stratejiler (liste) |
| `kaynaklar` | evet | APA biçiminde kaynak künyeleri (liste) |
| `durum` | evet | `taslak` veya `gozden_gecirildi` |
| `gozden_geciren` | hayır | Gözden geçiren kişinin adı |
| `surum` | evet | Tam sayı; içerik değişince artırılır |
| `sablon` | hayır | `1` (varsayılan) veya `2`. Şablon 2'de aşağıdaki bölümler zorunludur |
| `kunye_dogrulandi` | hayır | Künyeler (yazar, yıl, dergi, cilt, sayfa, yayınevi) yayın kayıtlarıyla karşılaştırılınca `true` yapılır. Metnin kaynağa uygunluğunu göstermez |

## Doküman şablonu 2 (Aşama 6 revizyonu)
Yeni dokümanlar şu bölümleri içerir (ek bölümler serbesttir):
- `## Kuramsal tanım`: kavramın literatürdeki tanımı, kendi cümlelerimizle
- `## Kullanım koşulu`: hangi kullanıcı durumunda ve hangi stratejide kullanılacağı
- `## Sınırlar`: ne için kullanılmayacağı, güvenlik uyarıları
- `## Kaynakça`: kısa atıflar (tam künye meta veride). Bu bölüm aramaya girmez.

Strateji adları: `sokratik_sorgulama`, `duygu_kesfi`, `destekleyici_yansitma`, `psikoegitim`,
`bilissel_yeniden_degerlendirme`, `davranissal_aktivasyon`, `problem_cozme`, `duygusal_dogrulama`,
`motivasyonel_gorusme`, `deger_ihtiyac_kesfi`, `nefes_gevseme`, `oz_sefkat`, `oz_farkindalik`.

Gündelik sohbette bütün etiketlerde, mesajın konusuna göre aranır (`app/strategy/rules.yaml`, `sohbet`
satırının `rag` listesi). Yalnızca `destekleyici_yansitma` ve `duygusal_dogrulama` etiketleri dışarıda
kalır; yoğun sıkıntıda (K3) `duygusal_dogrulama` aranır. Yeni bir etiket hem
`app/knowledge/documents.py` içindeki listeye hem o satıra hem buraya eklenmelidir.
