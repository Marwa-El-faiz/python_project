"""Importe un jeu de photos RÉELLES dans le catalogue Vistora (produits + images + photos de requête d'évaluation + vecteurs CBIR).

Deux sources :
  --clothing dataset_raw/clothing   le jeu « clothing-dataset » téléchargé par tools/fetch_clothing_dataset.py (catégorie Mode)
  --folder   MON_DOSSIER            n'importe quel jeu rangé  MON_DOSSIER/<Catégorie>/<Sous-catégorie>/photo.jpg
                                    (Catégorie = Maison, Mode, Beauté, Artisanat, Électronique ou Jouets ; sous-catégorie libre)
                                    ex. des jeux Kaggle « furniture », « electronics », « toys » rangés dans ces dossiers.

Options : --replace Mode,Maison   supprime d'abord les produits de ces catégories (les images factices comprises)
          --queries-per-class N   (--folder) met N photos par sous-catégorie de côté pour l'évaluation (jamais dans le catalogue)
          --per-class N           (--folder) nombre maximal de produits par sous-catégorie (défaut 150)
          --seed 2026             graine : le même jeu donne toujours le même catalogue
          --no-index              ne calcule pas les vecteurs du moteur de référence

Les prix, stocks, marques, étiquettes et noms de modèles sont SIMULÉS (les jeux d'images n'en contiennent pas) ; la
couleur dominante est calculée sur la photo. Aucune image n'est modifiée à part son redimensionnement (450 px max, JPEG q72).

Usage :  python tools/import_dataset.py --clothing dataset_raw/clothing --replace Mode
"""
import argparse
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from colors import dominant_color                       # noqa: E402
from config import CATEGORIES, CATEGORY_DIRS, DATASET_DIR, DB_PATH   # noqa: E402

IMAGE_MAX_SIDE = 450
EVAL_DIR = os.path.join(ROOT, "eval", "queries")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")

# clothing-dataset : étiquette d'origine -> (sous-catégorie, nom au singulier, fourchette de prix MAD)
CLOTHING = {
    "T-Shirt": ("T-shirts", "T-shirt", (79, 189)), "Longsleeve": ("Manches longues", "Haut manches longues", (99, 229)),
    "Pants": ("Pantalons", "Pantalon", (199, 449)), "Shoes": ("Chaussures", "Chaussures", (249, 899)),
    "Shirt": ("Chemises", "Chemise", (149, 349)), "Dress": ("Robes", "Robe", (199, 599)),
    "Outwear": ("Vestes et manteaux", "Veste", (349, 1299)), "Shorts": ("Shorts", "Short", (99, 249)),
    "Hat": ("Chapeaux", "Chapeau", (59, 199)), "Skirt": ("Jupes", "Jupe", (129, 329)), "Polo": ("Polos", "Polo", (99, 239)),
    "Blazer": ("Blazers", "Blazer", (399, 1199)), "Hoodie": ("Sweats à capuche", "Sweat à capuche", (189, 449)),
}
MODELS = ["Atlas", "Médina", "Souss", "Rif", "Chaouen", "Tanger", "Essaouira", "Zagora", "Dakhla", "Ifrane", "Merzouga", "Volubilis",
          "Anfa", "Agdal", "Gueliz", "Kasbah", "Oasis", "Sahara", "Ziz", "Draa", "Tafraout", "Imlil", "Taghazout", "Moulay"]
BRANDS = ["Atelier Zayna", "Dar Lalla", "Maison Anir", "Casa Denim", "Tifinagh Studio", "Rif & Co", "Souk Urbain", "Nour Fashion",
          "Medina Wear", "Atlas Basics", "Kenza Mode", "Oued Style", "Hayat Collection", "Sahara Label"]
COLOR_TEXT = {"Noir": "noir", "Blanc": "blanc", "Gris": "gris", "Rouge": "rouge", "Orange": "orange", "Jaune": "jaune", "Vert": "vert",
              "Bleu": "bleu", "Violet": "violet", "Rose": "rose", "Marron": "marron", "Beige": "beige"}


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "x"


def category_from_name(name):
    """'beaute', 'Beauté', 'BEAUTE' -> 'Beauté' (insensible à la casse et aux accents)."""
    key = slugify(name)
    for cat in CATEGORIES:
        if slugify(cat) == key:
            return cat
    raise SystemExit("Catégorie inconnue : %r (attendu : %s)" % (name, ", ".join(CATEGORIES)))


def clothing_items(folder):
    """Éléments (catégorie, sous-catégorie, nom singulier, fourchette de prix, fichier source, identifiant, rôle) du plan JSON."""
    with open(os.path.join(folder, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    items = []
    for role, key in (("catalogue", "catalogue"), ("query", "queries")):
        for label, ids in sorted(plan[key].items()):
            sub, singular, prices = CLOTHING[label]
            for i in ids:
                items.append(dict(category="Mode", subcategory=sub, singular=singular, prices=prices, role=role,
                                  src=os.path.join(folder, "images", i + ".jpg"), source_id=i))
    return items


def folder_items(folder, queries_per_class=0, per_class=150, seed=2026):
    """Éléments d'un dossier  <Catégorie>/<Sous-catégorie>/photo.jpg  (tirage déterministe)."""
    items, rng = [], random.Random(seed)
    for cat_dir in sorted(os.listdir(folder)):
        path = os.path.join(folder, cat_dir)
        if not os.path.isdir(path):
            continue
        category = category_from_name(cat_dir)
        for sub_dir in sorted(os.listdir(path)):
            sub = os.path.join(path, sub_dir)
            if not os.path.isdir(sub):
                continue
            files = sorted(f for f in os.listdir(sub) if f.lower().endswith(IMAGE_EXT))
            rng.shuffle(files)
            nice = sub_dir.replace("_", " ").replace("-", " ").strip()
            nice = nice[:1].upper() + nice[1:]
            for k, f in enumerate(files[:queries_per_class + per_class]):
                items.append(dict(category=category, subcategory=nice, singular=nice, prices=(59, 1499),
                                  role="query" if k < queries_per_class else "catalogue", src=os.path.join(sub, f),
                                  source_id=hashlib.md5((category + nice + f).encode()).hexdigest()[:12]))
    return items


def simulated_fields(item, seed, color, now=None):
    """Prix, stock, marque, étiquette, vente flash et texte, simulés de façon déterministe (graine + identifiant de la photo)."""
    rng = random.Random("%s:%s" % (seed, item["source_id"]))
    now = now or datetime.now(timezone.utc)
    lo, hi = item["prices"]
    price = max(9, int(round(rng.uniform(lo, hi) / 10) * 10 - 1))
    stock = 0 if rng.random() < .06 else (rng.randint(1, 5) if rng.random() < .12 else rng.randint(6, 80))
    badge = rng.choices(["", "Nouveau", "Best-seller"], weights=[86, 8, 6])[0]
    old_price = flash_end = None
    flash_stock = 0
    if rng.random() < .16:
        old_price = int(round(price * rng.uniform(1.15, 1.45) / 10) * 10 - 1)
        if old_price <= price:
            old_price = price + 20
        if stock > 0 and rng.random() < .5:
            sold = rng.randint(15, 75)
            flash_stock = max(stock, round(stock * 100 / (100 - sold)))
            flash_end = (now + timedelta(days=rng.randint(1, 9), hours=rng.randint(0, 20))).strftime("%Y-%m-%d %H:%M:%S")
    model = rng.choice(MODELS)
    name = "%s %s" % (item["singular"], model)
    desc = ("%s, coloris dominant %s, modèle %s. Fiche de démonstration : photo réelle issue d'un jeu de données public ; "
            "prix, stock et marque simulés." % (item["singular"], COLOR_TEXT.get(color, color or "neutre"), model))
    return dict(name=name, price=price, old_price=old_price, stock=stock, badge=badge or None, brand=rng.choice(BRANDS),
                description=desc, flash_end=flash_end, flash_stock=flash_stock)


def save_image(src, dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
        img.save(dest, "JPEG", quality=72, optimize=True)
        return img.copy()


def import_items(items, db_path=DB_PATH, dataset_dir=DATASET_DIR, eval_dir=EVAL_DIR, replace=(), seed=2026, log=print):
    """Écrit produits, images et photos de requête. Retourne {'products': n, 'queries': m, 'replaced': r}."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    replaced = 0
    try:
        for cat in replace:
            cat = category_from_name(cat)
            for pid, path in conn.execute("SELECT id, image_path FROM products WHERE category = ?", (cat,)).fetchall():
                if conn.execute("SELECT 1 FROM order_items WHERE product_id = ?", (pid,)).fetchone():
                    continue                                    # un produit déjà commandé reste (l'historique en a besoin)
                conn.execute("DELETE FROM products WHERE id = ?", (pid,))
                full = os.path.join(os.path.dirname(dataset_dir), path)
                if os.path.isfile(full) and os.path.realpath(full).startswith(os.path.realpath(dataset_dir)):
                    os.remove(full)
                replaced += 1
        n_products = n_queries = 0
        for item in sorted(items, key=lambda i: (i["category"], i["subcategory"], i["source_id"])):
            cat, sub, sid = item["category"], item["subcategory"], item["source_id"]
            if not os.path.isfile(item["src"]):
                log("  ! photo introuvable : %s" % item["src"])
                continue
            if item["role"] == "query":
                save_image(item["src"], os.path.join(eval_dir, CATEGORY_DIRS[cat], slugify(sub), sid[:12] + ".jpg"))
                n_queries += 1
                continue
            rel = "dataset/%s/%s-%s.jpg" % (CATEGORY_DIRS[cat], slugify(sub), sid[:8])
            img = save_image(item["src"], os.path.join(os.path.dirname(dataset_dir), rel))
            color = dominant_color(img)
            f = simulated_fields(item, seed, color)
            conn.execute("""INSERT INTO products (name, category, subcategory, color, price, old_price, image_path, brand, description,
                            stock, badge, flash_end, flash_stock) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (f["name"], cat, sub, color, f["price"], f["old_price"], rel, f["brand"], f["description"], f["stock"],
                          f["badge"], f["flash_end"], f["flash_stock"]))
            n_products += 1
        conn.commit()
    finally:
        conn.close()
    return {"products": n_products, "queries": n_queries, "replaced": replaced}


def fill_missing_colors(db_path=DB_PATH, root=ROOT):
    """Calcule la couleur dominante des produits qui n'en ont pas (ex. les images factices du catalogue de base)."""
    from colors import dominant_color_of_file
    conn = sqlite3.connect(db_path)
    n = 0
    try:
        for pid, path in conn.execute("SELECT id, image_path FROM products WHERE color IS NULL").fetchall():
            full = os.path.join(root, path)
            if os.path.isfile(full):
                conn.execute("UPDATE products SET color = ? WHERE id = ?", (dominant_color_of_file(full), pid))
                n += 1
        conn.commit()
    finally:
        conn.close()
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clothing")
    ap.add_argument("--folder")
    ap.add_argument("--replace", default="")
    ap.add_argument("--queries-per-class", type=int, default=0)
    ap.add_argument("--per-class", type=int, default=150)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--no-index", action="store_true")
    a = ap.parse_args(argv)
    if bool(a.clothing) == bool(a.folder):
        ap.error("indiquez exactement une source : --clothing ou --folder")
    items = clothing_items(a.clothing) if a.clothing else folder_items(a.folder, a.queries_per_class, a.per_class, a.seed)
    res = import_items(items, a.db, replace=[c for c in a.replace.split(",") if c.strip()], seed=a.seed)
    print("Importé : %(products)d produits, %(queries)d photos de requête d'évaluation, %(replaced)d produits remplacés." % res)
    print("Couleurs calculées pour %d produits supplémentaires." % fill_missing_colors(a.db))
    if not a.no_index:
        from cbir import baseline_engine
        n, missing = baseline_engine.rebuild(a.db)
        print("Vecteurs du moteur de référence : %d produits indexés, %d images illisibles." % (n, len(missing)))


if __name__ == "__main__":
    main()
