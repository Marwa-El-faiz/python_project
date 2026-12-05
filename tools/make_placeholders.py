"""Génère des images PLACEHOLDER pour tester l'interface (aucune vraie photo).
À remplacer par de vraies photos de produits avant les tests CBIR."""
import os
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "database"))
from seed_db import PRODUCTS  # noqa: E402

TINTS = {"Artisanat": "#E8D9C0", "Maison": "#DCE3EC", "Mode": "#E9DDE3", "Beauté": "#F3E6D3",
         "Électronique": "#D5DCE8", "Jouets": "#F6E4B8"}
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font(size):
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


for name, cat, *_rest in PRODUCTS:
    rel = _rest[-2]
    path = os.path.join(ROOT, "dataset", rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", (700, 700), TINTS.get(cat, "#E5E5E5"))
    d = ImageDraw.Draw(im)
    d.ellipse((190, 150, 510, 470), fill="#14213D")
    d.ellipse((250, 210, 450, 410), outline="#FCA311", width=10)
    y = 510
    for line in textwrap.wrap(name, 22):
        w = d.textlength(line, font=font(40))
        d.text(((700 - w) / 2, y), line, fill="#14213D", font=font(40))
        y += 52
    d.text((24, 660), "PLACEHOLDER — " + cat, fill="#5b6475", font=font(18))
    im.save(path, quality=88)
print("Placeholders créés dans dataset/")
