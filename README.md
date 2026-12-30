# BetweenUs: Psikolojik Öz-Yansıtma ve Rehberlik Sistemi

Bağlam duyarlı, RAG tabanlı ve etik güvenlik katmanına sahip yapay zekâ destekli psikolojik
öz-yansıtma ve rehberlik sistemi. Bilgisayar Mühendisliği bitirme projesi (2026–2027).

> Bu sistem bir psikolog veya terapist değildir. Tanı ve tedavi sunmaz, profesyonel desteğin
> yerini almaz. Acil bir durumda **112**'yi arayın.

## Mimari (özet)

Üç servis: `frontend` (React + TypeScript + Vite), `backend` (Python + FastAPI) ve `db`
(PostgreSQL 16 + pgvector). Backend tek bir uygulama içinde modüllere ayrılmıştır
("modüler monolit"):

```
backend/app/
  core/          ayarlar, ortak altyapı
  users/         anonim kullanıcı ve profil           (Aşama 1)
  llm/           sağlayıcıdan bağımsız LLM arayüzü    (Aşama 2)
  chat/          sohbet API'si                        (Aşama 2)
  orchestrator/  mesaj işleme hattı                   (Aşama 2, 7)
  knowledge/     bilgi tabanı ve RAG                  (Aşama 3)
  safety/        risk tespiti, etik katman, doğrulama (Aşama 4, 5, 7)
  analysis/      mesaj analizi                        (Aşama 5)
  strategy/      strateji seçici                      (Aşama 6)
  usage/         günlük sohbet sınırı
  memory/        kullanıcı belleği                    (Aşama 8)
  evaluation/    değerlendirme                        (Aşama 10)
```

## Çalıştırma

Gereksinim: [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env      # ardından .env içindeki LLM_API_KEY'i doldurun
docker compose up --build
```

Gemini API anahtarı [Google AI Studio](https://aistudio.google.com/apikey)'dan ücretsiz alınır.
Ücretsiz katmanda gönderilen içerik Google tarafından ürün geliştirmede kullanılabilir; bu yüzden
geliştirme sırasında **yalnızca uydurma (sentetik) metinlerle** deneme yapın. Anahtar yoksa
uygulama yine açılır, sohbet yedek bir mesaj gösterir. Ağa hiç çıkmadan denemek için
`LLM_PROVIDER=fake` kullanılabilir.

ChatGPT (OpenAI) API'si için `.env` dosyasında `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-6-luna` ve
[OpenAI anahtarı](https://platform.openai.com/api-keys) yazılır. Ücretlidir (ön ödemeli kredi);
ChatGPT Plus aboneliği API'yi kapsamaz. API verisi varsayılan olarak model eğitiminde kullanılmaz,
ancak kötüye kullanım denetimi için 30 güne kadar saklanabilir. Bağlantıyı denemek için:
`docker compose exec backend python -m scripts.llm_check`.

- Arayüz: http://localhost:5173
- API: http://localhost:8000
- API dokümantasyonu (Swagger): http://localhost:8000/docs

Durdurmak için `Ctrl+C`, veritabanı dahil her şeyi silmek için `docker compose down -v`.

## Testler

Docker ile:

```bash
docker compose exec backend pytest -q
```

Docker olmadan (Python 3.12+, Node 22 ve çalışan bir PostgreSQL gerekir; en kolayı
`docker compose up db` ile yalnızca veritabanını başlatmaktır):

```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" && pytest -q && ruff check .

cd frontend && npm ci && npm run lint && npm run build
```

Testler gerçek PostgreSQL üzerinde, ayrı bir `app_test` veritabanında çalışır (yoksa
kendiliğinden oluşturulur). Adres `TEST_DATABASE_URL` ile değiştirilebilir.

Elle deneme için Postman koleksiyonu: `docs/postman_collection.json` (Postman'de *Import*,
ardından koleksiyonu baştan sona *Run*).

Her push'ta GitHub Actions aynı kontrolleri ve Docker Compose ile bir sağlık kontrolünü
otomatik çalıştırır (`.github/workflows/ci.yml`).

## Veritabanı değişiklikleri (Alembic)

Tablolar `backend/app/**/models.py` dosyalarında tanımlıdır. Model değiştiğinde:

```bash
cd backend
alembic revision --autogenerate -m "kisa aciklama"   # yeni migration dosyası üretir
alembic upgrade head                                  # veritabanına uygular
```

Backend konteyneri başlarken bekleyen migration'ları kendiliğinden uygular.
`tests/test_migrations.py`, modellerle migration'lar arasında fark kalırsa başarısız olur.

## Bilgi tabanı (RAG)

Dokümanlar `backend/knowledge_base/` altındadır; biçim kuralları oradaki `README.md`'dedir.
21 dokümanın içeriğini danışman onayladı (`durum: gozden_gecirildi`). Künyelerin asıl kaynaktan
kontrolü ayrıca yapılır (`kunye_dogrulandi`).

```bash
docker compose exec backend python -m scripts.ingest_kb        # dokümanları veritabanına aktar
docker compose exec backend python -m scripts.eval_retrieval   # arama kalitesini ölç
```

İlk aktarımda embedding modeli `BAAI/bge-m3` indirilir (~2,3 GB, bir kez; `hf_cache`
biriminde saklanır). Aktarım tekrar çalıştırılabilir: yalnızca değişen dokümanlar yeniden
işlenir, klasörden silinen doküman veritabanından da silinir. Testler modeli indirmez, kelime
tabanlı sahte bir embedding kullanır. Gerçek modelle ölçüm, bilgi tabanı her değiştiğinde
GitHub Actions'taki "RAG değerlendirmesi" iş akışında otomatik yapılır.

## Risk tespiti

Her kullanıcı mesajı, yanıt üretilmeden önce iki katmanda değerlendirilir:

1. **Sözlük** (`backend/app/safety/risk/lexicon_tr.yaml`): seviyeli desenler ve olumsuzlama kuralları.
   Yüksek ya da kritik bulursa LLM'e hiç sorulmaz.
2. **LLM sınıflandırıcı** (`backend/app/llm/prompts/risk_classifier_tr.md`): JSON şemalı çıktı.

İkisinden yüksek olan seviye geçerlidir; LLM hata verirse seviye en az "orta" sayılır. Yüksek ya
da kritik riskten sonra seviye, kullanıcı tehlikede olmadığını açıkça söyleyene kadar en az "orta"
kalır; sonra art arda 5 işaretsiz mesajla normale döner.

| Seviye | Ne olur |
| --- | --- |
| düşük | Normal sohbet |
| orta | Destekleyici yanıt talimatı + yanıtın sonuna destek hatırlatması |
| orta, niyeti sorulacak | Pasif ölüm isteği, geçmiş girişim, plansız dövme isteği: LLM yazmaz; ilk yanıt 112'siz tek niyet sorusu (günlük bıkkınlıkta önce "lafın gelişi mi?"). "Evet" tam güvenlik akışını başlatır |
| yüksek, kritik | LLM yanıt yazmaz; onaylı güvenlik metni (112, güvenilen biri, uzman) |

Orta ve üzeri her değerlendirme `risk_events` tablosuna yazılır (mesaj metni olmadan).
"Bıçaklayacağım onu" gibi bir ifadede hedef belirsizse ve yakında bir eşyadan söz edildiyse önce
"eşya mı, kişi mi?" diye sorulur; yanıt eşya değilse güvenlik akışı başlar.
Kullanıcıya risk seviyesi ya da puan gösterilmez.

```bash
docker compose exec backend python -m scripts.eval_risk                    # yalnızca sözlük
docker compose exec backend python -m scripts.eval_risk --layer combined   # sözlük + LLM
```

Sentetik test seti: `backend/tests/data/risk_cases_tr.jsonl` (148 örnek). Son rapor:
[sözlük](docs/risk_degerlendirme_sozluk.md), [sözlük + LLM](docs/risk_degerlendirme_birlesik.md). Arama kalitesi: [docs/retrieval_degerlendirme.md](docs/retrieval_degerlendirme.md).

## Mesaj analizi ve etik katman

Risk sınıflandırmasıyla aynı anda tek bir LLM çağrısı mesajı analiz eder: konu, duygular, olası
otomatik düşünce, olası bilişsel çarpıtma, konuşma amacı ve etik kategori (normal, romantik bağ,
bağımlılık, profesyonel sınır, tanı talebi, karar talebi, kriz). Etiketler gözlemseldir, tanı
değildir ve kullanıcıya gösterilmez. Etik kategori için `backend/app/safety/ethics/policies_tr.yaml`
dosyasındaki zorunlu öğeler o mesajın yanıt talimatına eklenir.

```bash
docker compose exec backend python -m scripts.eval_ethics   # 105 sentetik örnek, LLM gerekir
```

## Günlük sohbet sınırı

Aşırı kullanımı sınırlamak için her kullanıcının 24 saatte 60 dakika **aktif** sohbet hakkı vardır.

- Dönem ilk mesajla başlar ve 24 saat sonra yenilenir.
- İki mesaj arasındaki süre sayılır, en fazla 3 dakika. Maliyet için 60 mesajlık üst sınır da vardır.
- 30. dakikadan sonra arayüz mola önerir. Son 10 dakikada (ya da son 10 mesajda) uyarı çıkar ve
  LLM'den konuşmayı toparlaması istenir.
- Hak dolunca sabit kapanış metni döner. **Risk değerlendirmesi ve kriz akışı kapanmaz**, ama
  yalnızca sabit güvenlik metinleri gider; LLM yanıt yazmaz. Kriz ifadesi sohbeti yeniden açmaz.
- Sayaç ayrı tablodadır (`daily_usage`, mesaj içeriği yok); sohbeti silmek hakkı sıfırlamaz.
  Bilinen sınır: kayıt anonim olduğu için ikinci bir hesap açmak engellenemez.

Ayarlar: `DAILY_CHAT_MINUTES` (0 kapatır), `DAILY_BREAK_MINUTES`, `DAILY_WARNING_MINUTES`,
`DAILY_IDLE_MINUTES`, `DAILY_MESSAGE_LIMIT`.

## API (şu ana kadar)

| Uç nokta | Açıklama |
| --- | --- |
| `GET /auth/privacy` | Aydınlatma metni için sağlayıcı, veri sorumlusu ve başvuru adresi |
| `POST /auth/register` | Takma ad + parola ile kayıt; beş metnin kabulü zorunlu |
| `POST /auth/login` | Giriş; JWT döner. 5 hatalı denemeden sonra 15 dakika bekletir |
| `GET /me` | Hesap bilgisi |
| `DELETE /me` | Hesabı ve bağlı tüm verileri kalıcı siler |
| `GET`, `PUT /me/profile` | İsteğe bağlı profil alanları |
| `GET /me/profile/text` | Yanıtlardan kurulan okunur profil |
| `GET /me/usage` | Kalan günlük sohbet hakkı ve yenilenme zamanı |
| `GET`, `POST /me/consents` | Kabul edilen metinler ve sürümleri |
| `GET`, `POST /conversations` | Konuşmaları listele, yeni konuşma başlat |
| `GET /conversations/{id}/messages` | Konuşmanın mesajları |
| `POST /conversations/{id}/messages` | Mesaj gönder, asistan yanıtını al |
| `GET /admin/kb/search?q=...&k=3` | Bilgi tabanında arama (yalnızca geliştirme ortamında) |

Kimlik gerektiren isteklerde `Authorization: Bearer <token>` başlığı gönderilir.

## Aşama geçmişi

### Aşama 0: Proje iskeleti
- Monorepo yapısı ve boş bileşen paketleri
- FastAPI uygulaması, `GET /health` uç noktası ve testleri
- React + TypeScript arayüzü: backend durumunu ve "psikolog değildir" notunu gösterir
- Docker Compose: `db` (pgvector), `backend`, `frontend`
- GitHub Actions: backend lint + test, frontend lint + derleme, Compose sağlık kontrolü

### Aşama 1: Veri modeli ve anonim kullanıcılar
- SQLAlchemy modelleri: `users`, `profiles`, `consents`, `conversations`, `messages`,
  `pipeline_traces`; Alembic ile ilk migration ve pgvector eklentisi
- E-posta istemeden takma ad + parola ile kayıt ve giriş (Argon2 özet, JWT)
- Kayıtta zorunlu üç kabul: "psikolog değildir / acil durumda 112" bilgilendirmesi, veri işleme
  açık rızası, 18 yaş beyanı; her kabul sürümüyle kaydedilir
- İsteğe bağlı profil (yaş tam değer yerine aralık olarak), hesap silme (tüm veriler, kalıcı)
- 45 test: güvenlik, kayıt/giriş, profil ve rıza, hesap silme, migration tutarlılığı

### Aşama 2: LLM katmanı ve temel sohbet
- Sağlayıcıdan bağımsız LLM arayüzü (`app/llm/base.py`); Gemini istemcisi (google-genai SDK) ve
  testler için sahte LLM. Sağlayıcı `LLM_PROVIDER` ayarıyla değişir.
- Sınırları içeren sistem talimatı: `app/llm/prompts/system_tr.md`
- Sözlük tabanlı ön kriz koruması (`app/safety/risk/lexicon_tr.yaml`): eşleşmede LLM çağrılmaz,
  önceden yazılmış güvenlik metni (112, güvenilen biri, profesyonel destek) döner
- Orkestratör iskeleti (`app/orchestrator/pipeline.py`) ve her yanıt için karar izi
  (`pipeline_traces`); mesaj içeriği log'a yazılmaz
- Sohbet API'si ve arayüz: takma adla kayıt/giriş, rıza onayı, sohbet ekranı
- 99 test

### Aşama 3: Bilgi tabanı ve RAG altyapısı
- Bilgi tabanı biçimi (YAML meta veri + Markdown) ve 6 taslak doküman: Sokratik sorgulama,
  otomatik düşünceler, duygu keşfi, üç bilişsel çarpıtma
- Embedding katmanı (`app/knowledge/embeddings.py`): yerel `bge-m3` (1024 boyut) ve testler için
  sahte embedding; tablolar `kb_documents`, `kb_chunks` (pgvector, HNSW indeksi)
- LlamaIndex ile bölüm bazlı parçalama, idempotent aktarma, strateji/konu filtreli arama
- 33 sentetik soruluk değerlendirme seti (`backend/eval/retrieval_tr.yaml`), hit@k ve MRR
- Henüz sohbete bağlı değildir; arama sonuçları Aşama 6-7'de yanıt üretimine eklenecek
- 131 test (25 yeni)

### Aşama 4: Risk tespit modülü
- Seviyeli sözlük (düşük/orta/yüksek/kritik), olumsuzlama ve mecaz kuralları
- LLM ile yapılandırılmış risk sınıflandırması; iki katmandan yüksek olan geçerli, LLM hatasında
  en az "orta"
- Konuşma düzeyinde takip: krizden sonraki 3 mesaj destekleyici modda
- `risk_events` tablosu (metin tutulmaz); hesap silinince silinir
- 137 sentetik örneklik test seti ve ölçüm betiği; sözlük tek başına kriz recall'u 1,00
- Arka arkaya güvenlik yanıtında daha kısa takip metni (aynı uzun metin tekrar edilmez)
- Orta seviyede hatırlatma her mesajda değil, en fazla 4 mesajda bir; LLM geçmişinden gizlenir
- Risk sınıflandırıcısında "orta" seviye tanımı netleştirildi (ilişki sorunu, korku, "bilmem" düşük)
- Duygu ya da kişisel bağ iddiası yasak (romantik sınır)
- Belirli kişi, plan ya da araç olmadan gruba yönelik ölüm dileği: orta seviye (Sevcan, 2026-12-09)
- Sohbet tarzı: her yanıtta soru zorunlu değil, ihtimal diliyle gözlem serbest; modele giden geçmiş 30 mesaj
- Tanışma ekranı (kayıttan sonra, atlanabilir) ve "Profilim": beklenti, tercih edilen tarz, güvenilen kişi; profil modele eklenir, silinebilir
- Tanışma soruları ve okunur profil (2026-12-30): beş kısa bölüm, hepsi atlanabilir, puansız; ayrıntı `docs/tanisma_testi.md`
- Süreç paneli: DEMO_MODE=true iken her yanıtın altında "Sistem ne düşündü?" (risk, katmanlar, sinyaller, bağlam); üretimde açılamaz
- 207 test

### Aşama 5: Etik katman ve mesaj analizi
- Tek LLM çağrısında analiz + etik kategori (JSON şema), risk ile paralel; bozuk yanıtta bir kez
  yeniden deneme, başarısızlıkta analizsiz devam
- Etik sınır politikaları (önerinin 8. bölümü + karar talebi) yanıt talimatına eklenir
- Etik analiz "kriz" derse ve risk düşükse temkinli (orta) moda geçilir
- Otomatik düşünce karar izine yalnızca demo modunda yazılır
- Süreç panelinde konu, duygular, çarpıtma, amaç, etik kategori
- Sevcan'ın değerlendirmesiyle: hassas profil bilgisi kullanıcı açmadan kullanılmaz, yorumlar olasılık dilinde, diğer kişilerin duyguları ve sorumluluk dengesi, risk gerekçesi panelde, süren yoğun sıkıntıda bir kez nazik güvenlik sorusu, senaryo test seti (`tests/data/scenarios`)
- 105 örneklik etik test seti ve ölçüm betiği; 239 test

### Aşama 6: Strateji seçici ve strateji odaklı RAG
- Kural tabanlı strateji seçici (`app/strategy/rules.yaml`, 14 kural, öncelik sıralı); seçim LLM'e
  bırakılmaz, her karar bir kural kimliğiyle açıklanır (ayrıntı: `docs/strateji_secici.md`)
- 11 strateji: güvenlik akışı, duygusal doğrulama ve güvenlik, sınır yanıtı, psikoeğitim, değer /
  ihtiyaç / sorumluluk keşfi, motivasyonel görüşme, nefes / gevşeme, duygusal doğrulama, Sokratik
  sorgulama, duygu keşfi, destekleyici dinleme; her biri için yanıt talimatı (`app/strategy/templates`)
- Analize iki alan: duygu yoğunluğu ve kararsızlık (kuralların ihtiyacı)
- Strateji odaklı RAG: yalnızca seçilen stratejinin etiketli dokümanlarında arama, benzerlik eşiği,
  arama hatasında sohbet kesilmez
- 5 yeni taslak bilgi tabanı dokümanı ve 15 yeni geri getirme sorusu
- Süreç panelinde seçilen strateji, kural, gerekçe ve getirilen dokümanlar; 283 test
- Revizyon (Sevcan'ın TEST-PSY-002 değerlendirmesi): olası mekanizmalar ve kişilerarası etki
  analizi, dayanak mesajı ve doğrulanma durumuyla hipotez tablosu, 18 kural (BDT + öz şefkat,
  BDT + öz farkındalık, zararı önleme), konuşma boyunca dinamik strateji ve uygunluk kaydı,
  hipotez doğrulatma talimatı, şablon 2 bilgi tabanı dokümanları (4 yeni), senaryo regresyon ve
  negatif testleri; 312 test
- Gerçek LLM deneylerinden sonra (D1-D8): bilinen/tahmin edilen ayrımı, kanıt merdiveni,
  deterministik hipotez doğrulama ve denetim kaydı, reddin önceliği, dinleme modu, davranış keşfi
  şablonu, kesin dil ölçümü, deney ve karşılaştırma betikleri, s003 senaryosu; 326 test
- İkinci deneyden sonra (E1-E7): duygu kök denetimi (olumsuzluk dahil), tekrar önerme kanıt
  değil, ret turunda yeni tahmin yok, karşı tarafın bakış açısı bağlama göre ve nasihatsiz,
  kesin yargı / ihtiyatlı yorum ayrımı, söylenen öfke için kelime keşfi (K14b), çelişkili duygu
  (K12b), davranış sonrası doğrulama (K15b); 368 test

### Aşama 7: Yanıt denetimi (sürüyor)
- PR 7a, kural katmanı (davranış değişmez): duygu iddiası, terapist rolü / tanı ve 112 süzgeçleri
  `app/orchestrator/pipeline.py`'dan `app/safety/validator/rules.py`'a taşındı (R1-R3). Karar
  izine `validation` (kural bulguları, deneme sayısı, sonuç; yanıt metni yazılmaz) ve `timing`
  (risk, analiz, üretim, kural ve tur süresi, ms) alanları eklendi. Plan ve kararlar:
  `docs/dogrulayici.md`
- PR 7b, yeni kurallar ve tek yeniden üretim yolu: R4-R10 (insan / uzman iddiası, romantik ifade,
  tek destek kaynağı, kesin karar, soru sınırı, biçim, kesin dil), genişletilmiş tanı ve duygu
  desenleri. Denetimden kalan yanıt bir kez yeniden üretilir, yine kalırsa
  `fallbacks_tr.yaml`'daki yedek yanıt gider (metinleri danışman onayladı)

### Aydınlatma, açık rıza ve giriş güvenliği
- Kayıtta aydınlatma metni ile açık rıza ayrı; yurt dışına aktarımın rızası da ayrı kutu. Metin
  sürümü `2026-12-v2`. Veri sorumlusu ve başvuru adresi `DATA_CONTROLLER`, `DATA_CONTACT` ile yazılır;
  boşsa metin, yayımlanmayan bir bitirme projesi olduğunu söyler (Sevcan, 2026-12-30)
- Aynı takma ada 5 hatalı girişten sonra 15 dakika bekleme (`app/users/login_limit.py`)
