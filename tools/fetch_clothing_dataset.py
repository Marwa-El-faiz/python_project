"""Télécharge un échantillon du jeu de données public « clothing-dataset » (Alexey Grigorev, photos réelles de vêtements).

Source : https://github.com/alexeygrigorev/clothing-dataset  (images 400×533 + images.csv des étiquettes)
Licence : voir le dépôt d'origine (jeu de données ouvert, usage pédagogique). À citer dans le rapport (voir SOURCES.md).

Usage (depuis la racine du projet) :
    python tools/fetch_clothing_dataset.py                 # écrit dataset_raw/clothing/
    python tools/fetch_clothing_dataset.py --per-class 120 --queries 10 --seed 2026

Choix déterministes (graine fixe) : pour chaque type de vêtement, `--queries` images sont mises de côté pour
l'évaluation CBIR (elles ne seront JAMAIS dans le catalogue), puis `--per-class` images alimentent le catalogue.
Ne demande que raw.githubusercontent.com ; reprend là où il s'est arrêté si des fichiers existent déjà.
"""
import argparse
import csv
import json
import os
import random
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

RAW = "https://raw.githubusercontent.com/alexeygrigorev/clothing-dataset/master/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dataset_raw", "clothing")
# étiquette d'origine -> (identifiant de sous-catégorie, nombre d'images pour le catalogue : proportion du --per-class)
LABELS = {"T-Shirt": 1.0, "Longsleeve": 1.0, "Pants": 1.0, "Shoes": 1.0, "Shirt": 0.8, "Dress": 0.8, "Outwear": 0.8,
          "Shorts": 0.8, "Hat": 0.6, "Skirt": 0.6, "Polo": 0.5, "Blazer": 0.5, "Hoodie": 0.5}


def get(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return True
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r, open(dest + ".part", "wb") as f:
                f.write(r.read())
            os.replace(dest + ".part", dest)
            return True
        except Exception:
            continue
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=120)
    ap.add_argument("--queries", type=int, default=10)
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args()
    os.makedirs(os.path.join(OUT, "images"), exist_ok=True)
    csv_path = os.path.join(OUT, "images.csv")
    if not get(RAW + "images.csv", csv_path):
        sys.exit("Impossible de télécharger images.csv (réseau ?).")
    by_label = {}
    with open(csv_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["label"] in LABELS:
                by_label.setdefault(row["label"], []).append(row["image"])
    rng = random.Random(a.seed)
    plan = {"catalogue": {}, "queries": {}}
    jobs = []
    for label in sorted(LABELS):
        ids = sorted(by_label.get(label, []))
        rng.shuffle(ids)
        q, rest = ids[:a.queries], ids[a.queries:]
        cat = rest[:max(1, round(a.per_class * LABELS[label]))]
        plan["queries"][label], plan["catalogue"][label] = q, cat
        jobs += q + cat
    print("%d images à récupérer…" % len(jobs))

    def fetch(i):
        return i, get(RAW + "images/%s.jpg" % i, os.path.join(OUT, "images", i + ".jpg"))

    failed = []
    with ThreadPoolExecutor(12) as ex:
        for n, (i, ok) in enumerate(ex.map(fetch, jobs), 1):
            if not ok:
                failed.append(i)
            if n % 200 == 0:
                print("  %d / %d" % (n, len(jobs)))
    bad = set(failed)                                   # on retire du plan les images introuvables
    for part in plan.values():
        for label in part:
            part[label] = [i for i in part[label] if i not in bad]
    with open(os.path.join(OUT, "plan.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": a.seed, "source": RAW, **plan}, f, indent=1)
    print("Terminé : %d images, %d échecs. Plan : %s" % (len(jobs) - len(failed), len(failed), os.path.join(OUT, "plan.json")))


if __name__ == "__main__":
    main()
