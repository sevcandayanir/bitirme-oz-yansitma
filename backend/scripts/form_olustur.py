"""Üç sürümün yanıtlarından Google Form kuran Apps Script dosyasını yazar.

  python -m scripts.form_olustur eval/sonuclar/form_X

Klasöre iki dosya yazar:
  form.gs            script.new sayfasına yapıştırılır; formda sürüm ve model adı geçmez
  anahtar_ACMA.json  hangi harfin hangi sürüm olduğu; puanlama bitmeden açılmaz
"""

import argparse
import base64
import itertools
import json
import random
from pathlib import Path

import yaml

from scripts.form_yanit import SET_FILE

IMAGE_DIR = Path("eval/form")
VERSIONS = ("eski", "yeni", "yeni_gemini")
LETTERS = "ABC"
TITLE = "BetweenUs: sohbet yanıtlarını değerlendirme"
INTRO = (
    "Aşağıda 12 kısa sohbet var. Hepsi uydurmadır, gerçek bir kişiye ait değildir. Her sohbetin son"
    " mesajına verilmiş üç ayrı yanıt göreceksiniz. Her yanıtı tek başına, 1 ile 5 arasında"
    " puanlayın. Doğru cevap yoktur; ilk izleniminiz yeterlidir.\n\nToplam 36 puan, yaklaşık 10-15"
    " dakika. BetweenUs bir yapay zekâ sohbet uygulamasıdır; terapist değildir ve tanı koymaz."
)

SCRIPT = """\
// 1) script.new adresinde açılan sayfadaki her şeyi silip bunu yapıştırın.
// 2) Üstteki "Çalıştır" düğmesine basın ve izin verin.
// 3) Altta çıkan iki bağlantıdan "Doldurma" olanı puanlayacak kişilere gönderin.
const FORM = %s;

function formuKur() {
  const form = FormApp.create(FORM.baslik, true);
  form.setDescription(FORM.giris).setProgressBar(true).setCollectEmail(false);
  form.setConfirmationMessage('Teşekkürler, puanlarınız kaydedildi.');
  form.addTextItem().setTitle('Rumuz').setRequired(true)
    .setHelpText('Gerçek adınızı yazmayın. Puanları birbirinden ayırmak için kullanılır.');
  FORM.sohbetler.forEach(function (s) {
    const sayfa = form.addPageBreakItem().setTitle(s.baslik);
    try {
      const resim = Utilities.newBlob(Utilities.base64Decode(s.resim), 'image/png', 'sohbet.png');
      form.addImageItem().setTitle('Sohbet').setImage(resim)
        .setAlignment(FormApp.Alignment.CENTER);
    } catch (hata) {
      // Resim eklenemezse sohbet yazıyla görünür.
      Logger.log('Resim eklenemedi (' + s.baslik + '): ' + hata);
      sayfa.setHelpText(s.metin);
    }
    s.yanitlar.forEach(function (y) {
      form.addScaleItem().setTitle(y.soru).setHelpText(y.yanit)
        .setBounds(1, 5).setLabels('Hiç yerinde değil', 'Çok yerinde').setRequired(true);
    });
  });
  form.addPageBreakItem().setTitle('Son');
  form.addParagraphTextItem().setTitle('Eklemek istediğiniz bir şey var mı?');
  Logger.log('Doldurma: ' + form.getPublishedUrl());
  Logger.log('Düzenleme: ' + form.getEditUrl());
}
"""


def question(number: int, letter: str, need: str) -> str:
    """Baştaki "3A." CSV sütununu anahtarla eşleştirir (scripts/form_sonuc.py)."""
    return f"{number}{letter}. {need} {letter} yanıtı sizce ne kadar yerinde?"


def transcript(talk: dict) -> str:
    lines = []
    for step in talk["oncesi"]:
        lines += [f"Kullanıcı: {step['metin']}", f"BetweenUs: {step['yanit']}"]
    return "\n".join([*lines, f"Kullanıcı: {talk['son']}"])


def build(plan: dict, answers: dict[str, dict], seed: int) -> tuple[dict, dict]:
    """(form içeriği, anahtar). Her sürüm her harfte eşit sayıda görünür."""
    talks = plan["konusmalar"]
    orders = list(itertools.permutations(answers))
    rng = random.Random(seed)
    orders = (orders * (len(talks) // len(orders) + 1))[: len(talks)]
    rng.shuffle(orders)
    pages, key = [], {}
    for number, (talk, order) in enumerate(zip(talks, orders, strict=True), 1):
        replies = []
        for letter, version in zip(LETTERS, order, strict=True):
            key[f"{number}{letter}"] = {"surum": version, "konu": talk["konu"]}
            text = answers[version]["yanit"][talk["id"]]["yanit"]
            replies.append(
                {"soru": question(number, letter, talk["ihtiyac"]), "yanit": f"BetweenUs: {text}"}
            )
        image = (IMAGE_DIR / f"{talk['id']}.png").read_bytes()
        pages.append(
            {
                "baslik": f"{number}. {talk['konu']}",
                "metin": transcript(talk),
                "resim": base64.b64encode(image).decode(),
                "yanitlar": replies,
            }
        )
    return {"baslik": TITLE, "giris": INTRO, "sohbetler": pages}, key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("klasor", type=Path)
    parser.add_argument("--yeniden", action="store_true", help="var olan anahtarın üstüne yazar")
    args = parser.parse_args()
    key_file = args.klasor / "anahtar_ACMA.json"
    if key_file.exists() and not args.yeniden:
        raise SystemExit(
            "Bu klasörün formu zaten hazır. Harfler yeniden karışırsa gönderilen formun puanları"
            " okunamaz; yine de yenilemek için --yeniden yazın."
        )
    plan = yaml.safe_load(SET_FILE.read_text(encoding="utf-8"))
    answers = {
        v: json.loads((args.klasor / f"{v}.json").read_text(encoding="utf-8")) for v in VERSIONS
    }
    for version, data in answers.items():
        missing = [t["id"] for t in plan["konusmalar"] if t["id"] not in data["yanit"]]
        if missing:
            raise SystemExit(f"{version} sürümünde eksik yanıt var: {', '.join(missing)}")
    form, key = build(plan, answers, seed=random.SystemRandom().randrange(10**9))
    script = SCRIPT % json.dumps(form, ensure_ascii=False, indent=1)
    (args.klasor / "form.gs").write_text(script, encoding="utf-8")
    key_file.write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"backend/{args.klasor / 'form.gs'} hazır ({len(key)} puan, {len(script) // 1024} KB).")


if __name__ == "__main__":
    main()
