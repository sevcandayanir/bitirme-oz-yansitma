#!/bin/bash
# Form yanıtları ve kişi testi, tek komutla (bilgisayarda, proje klasöründe):
#   bash backend/scripts/mac_olcum.sh
# Yarım kalırsa aynı gün aynı komut kaldığı yerden sürer. Konuşmaların hepsi uydurmadır.
set -euo pipefail
cd "$(dirname "$0")/../.."

ESKI=c444918 # karşılaştırılan önceki sürüm
KLASOR=eval/sonuclar/form_$(date +%Y%m%d)
calistir() { docker compose exec -T backend python -m "$@"; }

echo "1/6 Uygulama açılıyor"
docker compose up -d --build
for i in $(seq 60); do
  curl -fs http://localhost:8000/health >/dev/null 2>&1 && break
  if [ "$i" = 60 ]; then
    echo "Uygulama açılmadı. Şunun çıktısını gönderin: docker compose logs --tail 30 backend"
    exit 1
  fi
  sleep 3
done
calistir scripts.ingest_kb

echo "2/6 Anahtarlar deneniyor"
calistir scripts.anahtar_dene openai gemini

if [ -f "backend/$KLASOR/form.gs" ]; then
  # Gönderilmiş bir formun yanıtları ve harfleri değişmesin.
  echo "3-5/6 Bugünün formu zaten hazır (yenilemek için backend/$KLASOR klasörünü silin)"
else
  echo "3/6 Önceki sürümün yanıtları"
  rm -rf backend/eval/eski
  mkdir -p backend/eval/eski
  git archive "$ESKI:backend" app | tar -x -C backend/eval/eski
  calistir scripts.form_yanit --surum eski --eski eval/eski --saglayici openai --klasor "$KLASOR"

  echo "4/6 Yeni sürümün yanıtları (ChatGPT, sonra Gemini; Gemini yaklaşık 12 dakika sürer)"
  calistir scripts.form_yanit --surum yeni --saglayici openai --klasor "$KLASOR"
  calistir scripts.form_yanit --surum yeni_gemini --saglayici gemini --klasor "$KLASOR"

  echo "5/6 Form"
  calistir scripts.form_olustur "$KLASOR"
fi
if command -v pbcopy >/dev/null; then
  LC_ALL=en_US.UTF-8 pbcopy <"backend/$KLASOR/form.gs"
  echo "Form betiği kopyalandı. script.new adresini açın, sayfadaki her şeyi silip yapıştırın."
else
  echo "Form betiği: backend/$KLASOR/form.gs"
fi

echo "6/6 Uydurma kişilerle sohbet testi"
calistir scripts.kisi_testi
SAYFA=$(ls -t backend/eval/sonuclar/kisiler_*.html | head -1)
if command -v open >/dev/null; then open "$SAYFA"; fi
echo "Bitti. Sohbetler: $SAYFA"
