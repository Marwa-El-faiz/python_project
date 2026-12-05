"""MOTEUR CBIR — VERSION PROVISOIRE (bouchon) en attendant celle de Meriem.

Ce fichier est le POINT DE RACCORD entre l'application web (Marwa) et le moteur (Meriem).
Meriem : remplacez le contenu par le vrai moteur (ResNet50 / MobileNetV2 + similarité cosinus) ; Flask n'a rien d'autre à changer.

CONTRAT D'INTÉGRATION
---------------------
Obligatoire (défini dans le cahier des charges, section 12) :

    search_similar(image_path, top_k=10) -> [(product_id, similarity_score), ...]
      - image_path : chemin local de l'image téléversée (JPEG déjà validé et ré-encodé par Flask)
      - sortie : liste triée du plus similaire au moins similaire, au plus top_k éléments,
        product_id = id de la table products (int), similarity_score = float entre 0 et 1
      - un catalogue sans vecteur ou vide -> liste vide ; une erreur -> lever une exception (Flask l'affiche proprement)

Facultatif (PROPOSITION de Marwa, à valider ensemble ; Flask ne les appelle pas encore) :

    index_product(product_id, image_path) -> None
      Calcule le vecteur de l'image et l'associe à product_id (remplace l'ancien s'il existe).
    remove_product(product_id) -> bool
      Retire le vecteur de ce produit ; True s'il existait.

    Règle : les vecteurs sont rangés PAR product_id (dictionnaire ou tableau d'ids parallèle), jamais
    « dans l'ordre des lignes de la base », sinon un produit supprimé décale tous les suivants.

Chargement du modèle : une seule fois par processus (au premier appel, ou à l'import). Voir README, « Moteur CBIR ».
"""
import hashlib
import os
import random
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "database", "products.db")

IS_STUB = True        # Meriem : supprimez cette ligne (ou mettez False) dans le vrai moteur ; app.py coupe alors le rechargeur automatique

_VECTORS = {}         # product_id -> « vecteur » factice (le vrai moteur y mettra un vecteur numpy)
_REMOVED = set()      # produits retirés : exclus des résultats


def index_product(product_id, image_path):
    if not isinstance(product_id, int):
        raise TypeError("product_id doit être un entier")
    with open(image_path, "rb") as f:                       # lève FileNotFoundError si l'image n'existe pas
        _VECTORS[product_id] = hashlib.md5(f.read()).digest()
    _REMOVED.discard(product_id)


def remove_product(product_id):
    existed = product_id in _VECTORS
    _VECTORS.pop(product_id, None)
    _REMOVED.add(product_id)
    return existed


def search_similar(image_path, top_k=10):
    with open(image_path, "rb") as f:
        seed = int(hashlib.md5(f.read()).hexdigest(), 16)
    conn = sqlite3.connect(DB_PATH)
    ids = [r[0] for r in conn.execute("SELECT id FROM products") if r[0] not in _REMOVED]
    conn.close()
    if not ids:
        return []
    random.Random(seed).shuffle(ids)
    n = min(top_k, len(ids))
    # scores décroissants fictifs de 0.96 à ~0.40
    return [(pid, round(0.96 - i * (0.56 / max(n - 1, 1)), 4)) for i, pid in enumerate(ids[:n])]
