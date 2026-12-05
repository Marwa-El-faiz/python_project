"""Couleur dominante d'une photo de produit (heuristique simple, sans modèle) : sert de filtre « Couleur ».

Le fond des photos de catalogue est souvent blanc ou uni : on ne regarde que le centre de l'image et on ignore le blanc
tant qu'une vraie couleur occupe au moins 12 % des pixels du centre.
"""
from PIL import Image

COLORS = ["Noir", "Blanc", "Gris", "Rouge", "Orange", "Jaune", "Vert", "Bleu", "Violet", "Rose", "Marron", "Beige"]
BACKGROUND = ("Blanc", "Gris")


def name_pixel(h, s, v):
    """h en degrés (0-360), s et v entre 0 et 1 -> nom de couleur français."""
    if v < 0.20:
        return "Noir"
    if s < 0.12:
        return "Blanc" if v > 0.82 else ("Gris" if v > 0.35 else "Noir")
    if s < 0.28 and v > 0.70 and 20 <= h < 60:
        return "Beige"
    if h < 15 or h >= 345:
        return "Rouge" if v > 0.45 or s > 0.6 else "Marron"
    if h < 40:
        return "Orange" if v > 0.7 and s > 0.6 else "Marron"
    if h < 68:
        return "Jaune" if s > 0.45 and v > 0.6 else ("Beige" if v > 0.6 else "Marron")
    if h < 165:
        return "Vert"
    if h < 255:
        return "Bleu"
    if h < 290:
        return "Violet"
    return "Rose" if v > 0.5 else "Violet"


def dominant_color(img):
    """Nom de la couleur dominante (PIL.Image) ; 'Blanc' si l'image est quasi unie claire."""
    img = img.convert("RGB")
    w, h = img.size
    img = img.crop((int(w * .15), int(h * .15), int(w * .85), int(h * .85))).resize((48, 48))
    counts = {}
    for hh, ss, vv in img.convert("HSV").getdata():
        key = name_pixel(hh * 360 / 255, ss / 255, vv / 255)
        counts[key] = counts.get(key, 0) + 1
    total = sum(counts.values())
    colored = {k: n for k, n in counts.items() if k not in BACKGROUND}
    if colored and max(colored.values()) / total >= 0.12:
        return max(colored, key=colored.get)
    return max(counts, key=counts.get)


def dominant_color_of_file(path):
    with Image.open(path) as img:
        return dominant_color(img)
