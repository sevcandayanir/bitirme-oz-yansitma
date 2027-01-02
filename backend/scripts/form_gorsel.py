"""Form setindeki sohbetleri mesajlaşma ekranı gibi resme çevirir (eval/form/<id>.png).

Google Form yazıyı balon içinde gösteremediği için kullanılır. Yalnızca set değişince çalıştırılır;
uygulamanın bağımlılığı değildir: Node için playwright, Python için pillow ve pyyaml gerekir.
  python scripts/form_gorsel.py
"""

import hashlib
import html
import json
import subprocess
import tempfile
from pathlib import Path

import yaml

SET_FILE = Path("eval/form_seti_tr.yaml")
IMAGE_DIR = Path("eval/form")
FONTS = Path("../frontend/src/fonts").resolve()
WIDTH = 400

PAGE = """<meta charset="utf-8"><style>
@font-face {{ font-family: F; src: url('file://{fonts}/figtree-latin-ext-wght-normal.woff2');
  font-weight: 300 900; unicode-range: U+0100-02BA; }}
@font-face {{ font-family: F; src: url('file://{fonts}/figtree-latin-wght-normal.woff2');
  font-weight: 300 900; unicode-range: U+0000-00FF, U+0131, U+2000-206F; }}
body {{ margin: 0; width: {width}px; font: 16px/1.4 F, sans-serif; color: #3a2233; }}
#s {{ background: #fdf1f5; padding: 14px; display: flex; flex-direction: column; gap: 4px; }}
.kim {{ font-size: 12.5px; color: #6c5564; margin: 6px 6px 0; }}
.m {{ max-width: 78%; padding: 9px 13px; border-radius: 18px; }}
.u {{ align-self: flex-end; background: #b64a71; color: #fff; border-bottom-right-radius: 5px; }}
.b {{ align-self: flex-start; background: #fff; border-bottom-left-radius: 5px; }}
</style><div id="s">{body}</div>"""


def fingerprint(talk: dict) -> str:
    """Resmin hangi metinden çizildiği; metin değişip resim eski kalmasın."""
    text = json.dumps([talk["oncesi"], talk["son"]], ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def body(talk: dict) -> str:
    def bubble(kind: str, name: str, text: str) -> str:
        shown = "" if kind == "u" else f'<div class="kim">{name}</div>'
        return f'{shown}<div class="m {kind}">{html.escape(text.strip())}</div>'

    parts = []
    for step in talk["oncesi"]:
        parts += [bubble("u", "Kullanıcı", step["metin"]), bubble("b", "BetweenUs", step["yanit"])]
    return "".join([*parts, bubble("u", "Kullanıcı", talk["son"])])


DRAW = """
const { chromium } = require('playwright');
(async () => {
  const [width, ...files] = process.argv.slice(1);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: +width, height: 300 },
    deviceScaleFactor: 1.75 });
  for (const file of files) {
    await page.goto('file://' + file);
    await page.evaluate(() => document.fonts.ready);
    await page.locator('#s').screenshot({ path: file.replace('.html', '.png') });
  }
  await browser.close();
})();
"""


def main() -> None:
    from PIL import Image

    talks = yaml.safe_load(SET_FILE.read_text(encoding="utf-8"))["konusmalar"]
    IMAGE_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        files = [Path(temp) / f"{talk['id']}.html" for talk in talks]
        for file, talk in zip(files, talks, strict=True):
            file.write_text(PAGE.format(fonts=FONTS, width=WIDTH, body=body(talk)), "utf-8")
        subprocess.run(["node", "-e", DRAW, str(WIDTH), *map(str, files)], check=True)
        for file in files:
            image = Image.open(file.with_suffix(".png")).convert("RGB")
            # Az renkli resim, betiğe gömülünce küçük kalır.
            image.quantize(16).save(IMAGE_DIR / f"{file.stem}.png", optimize=True)
    marks = {t["id"]: fingerprint(t) for t in talks}
    (IMAGE_DIR / "ozet.json").write_text(json.dumps(marks, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
