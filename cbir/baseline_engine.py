"""MOTEUR CBIR DE RÉFÉRENCE (classique, sans réseau de neurones) : couleur + contours + silhouette, similarité cosinus.

Rôle : donner à l'application un moteur RÉEL, fonctionnel et mesurable (numpy + Pillow seulement) pour tester toutes les
fonctions de recherche visuelle. Ce n'est PAS le moteur « ResNet / MobileNet » de Meriem : il sert de point de comparaison
(baseline) pour le rapport. Pour brancher le moteur de Meriem : VISTORA_ENGINE=cbir_engine (voir cbir/active.py).

Contrat (identique à cbir_engine.py) :
    search_similar(image_path, top_k=10) -> [(product_id, score), ...]    score entre 0 et 1, trié décroissant
    index_product(product_id, image_path) -> None
    remove_product(product_id) -> bool

Descripteur (3 blocs normalisés, concaténés ; le produit scalaire est donc une moyenne pondérée de 3 similarités cosinus) :
  1. couleur   : histogramme HSV (8 teintes × 3 saturations × 3 valeurs) de l'image entière et de son centre, racine carrée ;
  2. contours  : histogramme d'orientation des gradients (8 directions) sur une grille 4×4 (esprit HOG) ;
  3. silhouette: masque « objet / fond » (fond = couleur médiane du bord de la photo) réduit à 14×14.
Les vecteurs sont rangés PAR product_id dans features/baseline_vectors.npz (jamais « dans l'ordre des lignes » de la base).
"""
import os
import sqlite3
import threading

import numpy as np
from PIL import Image, ImageOps

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE, "database", "products.db")
DATASET_ROOT = BASE
STORE_PATH = os.path.join(BASE, "features", "baseline_vectors.npz")

IS_STUB = False
NAME = "baseline (couleur + contours + silhouette)"
EDGE_GRID, EDGE_BINS, EDGE_SIZE, SHAPE_SIZE = 6, 8, 96, 14      # finesse des blocs « contours » et « silhouette »
WEIGHTS = {"color": 0.1, "edges": 1.0, "shape": 0.15}     # choisis en comparant quelques réglages en leave-one-out sur le catalogue (les contours dominent : la couleur varie trop pour un même type de vêtement)
SCORE_FLOOR = 0.55                                          # cosinus en dessous duquel le score affiché vaut 0 (étale les scores sur 0-1)

_LOCK = threading.RLock()
_STATE = {"ids": np.zeros(0, dtype=np.int64), "matrix": np.zeros((0, 0), dtype=np.float32), "loaded_from": None}


# ----------------------------------------------------------------------------- descripteur
def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


def _hsv_hist(hsv):
    h, s, v = hsv[..., 0] // 32, hsv[..., 1] // 86, hsv[..., 2] // 86          # 8 × 3 × 3 (valeurs 0-255 -> classes)
    idx = (h.astype(int) * 9 + np.minimum(s, 2).astype(int) * 3 + np.minimum(v, 2).astype(int)).ravel()
    hist = np.bincount(idx, minlength=72).astype(np.float64)
    return np.sqrt(hist / max(hist.sum(), 1))


def blocks_of(img):
    """Image PIL -> les 3 blocs du descripteur (dict de vecteurs normalisés)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    small = img.resize((96, 96), Image.BILINEAR)
    rgb = np.asarray(small, dtype=np.float64)
    hsv = np.asarray(small.convert("HSV"))
    # 1. couleur : image entière + centre
    center = hsv[24:72, 24:72]
    color = np.concatenate([_hsv_hist(hsv), _hsv_hist(center)])
    # 2. contours (HOG léger) sur 64 × 64 niveaux de gris
    size, grid, nb = EDGE_SIZE, EDGE_GRID, EDGE_BINS
    gray = np.asarray(small.convert("L").resize((size, size)), dtype=np.float64)
    gy, gx = np.gradient(gray)
    mag = np.hypot(gx, gy)
    ang = (np.arctan2(gy, gx) % np.pi) / np.pi * nb
    bins = np.minimum(ang.astype(int), nb - 1)
    step, cells = size // grid, []
    for i in range(grid):
        for j in range(grid):
            sl = (slice(i * step, (i + 1) * step), slice(j * step, (j + 1) * step))
            cell = np.bincount(bins[sl].ravel(), weights=mag[sl].ravel(), minlength=nb)
            cells.append(_unit(cell))
    edges = np.sqrt(np.concatenate(cells))
    # 3. silhouette : écart à la couleur médiane du bord
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(rgb - bg, axis=2)
    mask = (dist > 38).astype(np.float64)
    shape = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize((SHAPE_SIZE, SHAPE_SIZE), Image.BOX), dtype=np.float64) / 255
    shape = shape.ravel()
    if shape.sum() < 1e-6:                                       # photo unie : pas de silhouette exploitable
        shape = np.full_like(shape, 1 / len(shape))
    return {"color": _unit(color), "edges": _unit(edges), "shape": _unit(shape)}


def combine(blocks, weights=None):
    """3 blocs -> un vecteur de norme 1 ; le produit scalaire de deux vecteurs = moyenne pondérée des 3 cosinus."""
    w = weights or WEIGHTS
    vec = np.concatenate([blocks[k] * np.sqrt(w[k]) for k in ("color", "edges", "shape")])
    return _unit(vec).astype(np.float32)


def describe(img, weights=None):
    """Image PIL -> vecteur float32 de norme 1."""
    return combine(blocks_of(img), weights)


def describe_file(path):
    with Image.open(path) as img:
        img.load()
        return describe(img)


def to_score(cosine):
    """Cosinus (0,55 à 1) -> score 0 à 1 : étale la plage utile pour que le seuil d'affichage ait un sens."""
    return float(min(1.0, max(0.0, (cosine - SCORE_FLOOR) / (1 - SCORE_FLOOR))))


# ----------------------------------------------------------------------------- stockage des vecteurs
def _load():
    with _LOCK:
        if _STATE["loaded_from"] == STORE_PATH:
            return
        ids, matrix = np.zeros(0, dtype=np.int64), np.zeros((0, 0), dtype=np.float32)
        if os.path.exists(STORE_PATH):
            data = np.load(STORE_PATH)
            ids, matrix = data["ids"].astype(np.int64), data["matrix"].astype(np.float32)
        _STATE.update(ids=ids, matrix=matrix, loaded_from=STORE_PATH)


def _save():
    os.makedirs(os.path.dirname(STORE_PATH), exist_ok=True)
    tmp = STORE_PATH + ".tmp.npz"
    np.savez_compressed(tmp, ids=_STATE["ids"], matrix=_STATE["matrix"])
    os.replace(tmp, STORE_PATH)


def reset():
    """Oublie les vecteurs en mémoire (les tests changent STORE_PATH)."""
    with _LOCK:
        _STATE.update(ids=np.zeros(0, dtype=np.int64), matrix=np.zeros((0, 0), dtype=np.float32), loaded_from=None)


def size():
    _load()
    return int(len(_STATE["ids"]))


def index_product(product_id, image_path):
    if not isinstance(product_id, int):
        raise TypeError("product_id doit être un entier")
    vec = describe_file(image_path)                      # lève FileNotFoundError / erreur Pillow si l'image est illisible
    with _LOCK:
        _load()
        ids, matrix = _STATE["ids"], _STATE["matrix"]
        hit = np.where(ids == product_id)[0]
        if len(hit):
            matrix[hit[0]] = vec
        else:
            _STATE["ids"] = np.append(ids, product_id)
            _STATE["matrix"] = vec[None, :] if matrix.size == 0 else np.vstack([matrix, vec])
        _save()


def remove_product(product_id):
    with _LOCK:
        _load()
        keep = _STATE["ids"] != product_id
        existed = not keep.all()
        if existed:
            _STATE["ids"], _STATE["matrix"] = _STATE["ids"][keep], _STATE["matrix"][keep]
            _save()
        return bool(existed)


def search_similar(image_path, top_k=10):
    with _LOCK:
        _load()
        ids, matrix = _STATE["ids"], _STATE["matrix"]
    if len(ids) == 0:
        return []
    cos = matrix @ describe_file(image_path)
    order = np.argsort(-cos, kind="stable")[:max(0, int(top_k))]
    return [(int(ids[i]), round(to_score(float(cos[i])), 4)) for i in order]


def rebuild(db_path=DB_PATH, root=DATASET_ROOT, progress=None):
    """Recalcule TOUS les vecteurs depuis la base (produit -> image_path). Retourne (indexés, manquants)."""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT id, image_path FROM products ORDER BY id").fetchall()
    finally:
        conn.close()
    ids, vecs, missing = [], [], []
    for n, (pid, path) in enumerate(rows, 1):
        full = os.path.join(root, path)
        try:
            vecs.append(describe_file(full))
            ids.append(pid)
        except (OSError, ValueError):
            missing.append(pid)
        if progress and n % 200 == 0:
            progress(n, len(rows))
    with _LOCK:
        _STATE["ids"] = np.array(ids, dtype=np.int64)
        _STATE["matrix"] = np.vstack(vecs).astype(np.float32) if vecs else np.zeros((0, 0), dtype=np.float32)
        _STATE["loaded_from"] = STORE_PATH
        _save()
    return len(ids), missing
