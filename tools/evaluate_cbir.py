"""Évalue le moteur CBIR : Precision@K, taux de bonne réponse en tête, rang du premier bon résultat, et propose un seuil.

C'est l'outil des tests de pertinence (cahier des charges §15, « Pertinence ») et du calibrage du seuil (README, « Seuil d'affichage »).
Il fonctionne avec n'importe quel moteur respectant le contrat `search_similar(image_path, top_k) -> [(product_id, score), ...]`.

Deux modes :
  --queries DOSSIER   (défaut : eval/queries si non vide) photos de requête rangées par catégorie :
                      eval/queries/maison/photo1.jpg, eval/queries/mode/photo2.jpg ... (noms de dossiers = ceux de dataset/).
                      C'est le vrai test : utilisez des photos DIFFÉRENTES de celles du catalogue (prises par vous, téléphone…).
  --self              chaque image du catalogue sert de requête ; elle est exclue des résultats, et les « bons » résultats sont
                      les autres produits de sa catégorie. Test rapide, mais optimiste (mêmes photos que le catalogue).

Usage :  python tools/evaluate_cbir.py --self
         python tools/evaluate_cbir.py --queries eval/queries --out eval/rapport.md
Un fichier JSON (--json) conserve les résultats bruts pour le rapport.

Niveau d'évaluation (--level) :
  category      (défaut) un résultat est « bon » s'il est de la bonne catégorie (Mode, Maison…)
  subcategory   un résultat est « bon » s'il est de la bonne SOUS-catégorie (Robes, Chaussures…) : beaucoup plus exigeant.
                Les requêtes sont alors rangées eval/queries/<catégorie>/<sous-catégorie>/photo.jpg (sorties de tools/import_dataset.py).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from config import CATEGORY_DIRS, DATASET_DIR, DB_PATH  # noqa: E402

KS = (1, 3, 5)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")


# ----------------------------------------------------------------------------- métriques (fonctions pures, testées)
def precision_at_k(relevant_flags, k):
    """Part de bons résultats parmi les k premiers. Si moins de k résultats sont renvoyés, on divise quand même par k."""
    return sum(1 for f in relevant_flags[:k] if f) / k


def reciprocal_rank(relevant_flags):
    """1 / rang du premier bon résultat (0 s'il n'y en a aucun)."""
    for i, flag in enumerate(relevant_flags, 1):
        if flag:
            return 1 / i
    return 0.0


def suggest_threshold(samples, beta=0.5):
    """Cherche le seuil de score qui sépare le mieux bons et mauvais résultats.

    samples : [(score, est_bon), ...] pour tous les résultats de toutes les requêtes. Critère : score F-bêta (bêta < 1 : on préfère
    ne rien afficher plutôt qu'afficher un mauvais produit). Retourne un dict, ou None s'il manque des bons ou des mauvais résultats.
    """
    good = [s for s, ok in samples if ok]
    bad = [s for s, ok in samples if not ok]
    if not good or not bad:
        return None
    best = None
    for t in sorted({s for s, _ in samples}):
        kept_good = sum(1 for s in good if s >= t)
        kept_all = kept_good + sum(1 for s in bad if s >= t)
        precision, recall = kept_good / kept_all, kept_good / len(good)
        f = (1 + beta ** 2) * precision * recall / (beta ** 2 * precision + recall) if precision + recall else 0
        if best is None or f >= best["f"]:          # à égalité, on garde le seuil le plus haut
            best = dict(threshold=t, precision=precision, recall=recall, f=f)
    best["good_median"], best["bad_median"] = median(good), median(bad)
    best["separation"] = best["good_median"] - best["bad_median"]
    return best


def median(values):
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def evaluate(search, queries, categories, top_k=10, ks=KS):
    """queries : [(chemin, catégorie attendue, id à exclure ou None)]. categories : {product_id: catégorie}.
    Retourne un dict de résultats (par requête et agrégé)."""
    per_query, samples = [], []
    for path, expected, exclude in queries:
        ranked = [(pid, float(score)) for pid, score in search(path, top_k=top_k + (1 if exclude else 0)) if pid != exclude][:top_k]
        flags = [categories.get(pid) == expected for pid, _ in ranked]
        best = ranked[0][1] if ranked else 0
        samples += [(score, ok) for (_, score), ok in zip(ranked, flags)]
        per_query.append(dict(query=os.path.basename(path), expected=expected, flags=flags, scores=[s for _, s in ranked],
                              top1_category=categories.get(ranked[0][0]) if ranked else None,
                              p={k: precision_at_k(flags, k) for k in ks}, rr=reciprocal_rank(flags), best=best))
    n = len(per_query) or 1
    by_cat = {}
    for q in per_query:
        by_cat.setdefault(q["expected"], []).append(q)
    summary = dict(n_queries=len(per_query),
                   p={k: sum(q["p"][k] for q in per_query) / n for k in ks},
                   top1=sum(1 for q in per_query if q["flags"][:1] == [True]) / n,
                   mrr=sum(q["rr"] for q in per_query) / n,
                   by_category={c: dict(n=len(qs), **{"p%d" % k: sum(q["p"][k] for q in qs) / len(qs) for k in ks})
                                for c, qs in by_cat.items()},
                   threshold_absolute=suggest_threshold(samples),
                   threshold_relative=suggest_ratio(per_query))
    return dict(summary=summary, queries=per_query)


def suggest_ratio(per_query, beta=0.5):
    """Même recherche pour le mode relatif : le score est divisé par le meilleur score de sa recherche."""
    samples = [(s / q["best"], ok) for q in per_query if q["best"] > 0 for s, ok in zip(q["scores"], q["flags"])]
    return suggest_threshold(samples, beta)


# ----------------------------------------------------------------------------- jeux de requêtes
def slug(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def label(category, subcategory, level):
    return "%s / %s" % (category, subcategory) if level == "subcategory" and subcategory else category


def categories_from_db(db_path, level="category"):
    """{product_id: étiquette} ; au niveau « subcategory », « Mode / Robes » (ou la catégorie seule si le produit n'a pas de sous-catégorie)."""
    conn = sqlite3.connect(db_path)
    try:
        has_sub = "subcategory" in {r[1] for r in conn.execute("PRAGMA table_info(products)")}
        sql = "SELECT id, category, subcategory FROM products" if has_sub else "SELECT id, category, NULL FROM products"
        return {pid: label(cat, sub, level) for pid, cat, sub in conn.execute(sql)}
    finally:
        conn.close()


def queries_from_folder(folder, level="category", db_path=None):
    by_dir = {v: k for k, v in CATEGORY_DIRS.items()}
    subs = {}
    if level == "subcategory" and db_path:
        conn = sqlite3.connect(db_path)
        try:
            subs = {(cat, slug(sub)): sub for cat, sub in conn.execute(
                "SELECT DISTINCT category, subcategory FROM products WHERE subcategory IS NOT NULL")}
        finally:
            conn.close()
    queries = []
    for name in sorted(os.listdir(folder)):
        sub = os.path.join(folder, name)
        if not os.path.isdir(sub):
            continue
        if name not in by_dir:
            raise SystemExit("Dossier de requêtes inconnu : %r (attendu : %s)" % (name, ", ".join(sorted(by_dir))))
        cat = by_dir[name]
        queries += [(os.path.join(sub, f), cat, None) for f in sorted(os.listdir(sub)) if f.lower().endswith(IMAGE_EXT)]
        for sub_name in sorted(d for d in os.listdir(sub) if os.path.isdir(os.path.join(sub, d))):      # <catégorie>/<sous-catégorie>/photo.jpg
            expected = label(cat, subs.get((cat, sub_name), sub_name), level)
            sd = os.path.join(sub, sub_name)
            queries += [(os.path.join(sd, f), expected, None) for f in sorted(os.listdir(sd)) if f.lower().endswith(IMAGE_EXT)]
    return queries


def queries_from_catalogue(db_path, level="category"):
    labels = categories_from_db(db_path, level)
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT id, image_path FROM products ORDER BY id").fetchall()
    finally:
        conn.close()
    base = os.path.dirname(DATASET_DIR)
    return [(os.path.join(base, path), labels[pid], pid) for pid, path in rows if os.path.exists(os.path.join(base, path))]


# ----------------------------------------------------------------------------- rapport
def pct(x):
    return "%.0f %%" % (100 * x)


def render_report(result, engine_name, stub, mode, top_k):
    s = result["summary"]
    out = ["# Évaluation du moteur CBIR", "", "- Moteur : `%s`%s" % (engine_name, " — **BOUCHON : ces chiffres n'ont aucune valeur**" if stub else ""),
           "- Mode : %s · %d requêtes · top_k = %d" % (mode, s["n_queries"], top_k), ""]
    if mode.startswith("catalogue"):
        out += ["> Dans ce mode, une catégorie de N produits n'offre que N−1 bons résultats : Precision@K est plafonnée "
                "(ex. 40 % à K=5 avec 3 produits par catégorie). Pour des chiffres représentatifs, utilisez `--queries`.", ""]
    out += ["## Résultats globaux", "", "| Mesure | Valeur |", "|---|---|"]
    out += ["| Precision@%d | %s |" % (k, pct(v)) for k, v in s["p"].items()]
    out += ["| Bonne catégorie en 1re position | %s |" % pct(s["top1"]), "| Rang moyen inverse (MRR) | %.2f |" % s["mrr"], ""]
    out += ["## Par catégorie", "", "| Catégorie | Requêtes | " + " | ".join("P@%d" % k for k in KS) + " |", "|---|---|" + "---|" * len(KS)]
    for cat, v in sorted(s["by_category"].items()):
        out.append("| %s | %d | %s |" % (cat, v["n"], " | ".join(pct(v["p%d" % k]) for k in KS)))
    out += ["", "## Confusions (requêtes dont le 1er résultat est d'une autre catégorie)", ""]
    wrong = [q for q in result["queries"] if q["flags"][:1] != [True]]
    out += ["- `%s` (%s) → 1er résultat : %s" % (q["query"], q["expected"], q["top1_category"] or "aucun") for q in wrong] or ["Aucune."]
    out += ["", "## Seuil d'affichage proposé", ""]
    for label, key, var in (("Mode absolu", "threshold_absolute", "VISTORA_MIN_SCORE"), ("Mode relatif", "threshold_relative", "VISTORA_RELATIVE_RATIO")):
        t = s[key]
        if t is None:
            out.append("- %s : impossible à calculer (il faut des bons ET des mauvais résultats)." % label)
        else:
            out.append("- %s : `%s=%.2f` → précision %s, rappel %s (médiane des bons scores %.2f, des mauvais %.2f)."
                       % (label, var, t["threshold"], pct(t["precision"]), pct(t["recall"]), t["good_median"], t["bad_median"]))
    out += ["", "Si l'écart entre bons et mauvais scores est faible, le seuil ne sépare pas vraiment : préférer le mode relatif, ",
            "ou améliorer le moteur. Une proximité visuelle n'est pas une identité de catégorie (cahier des charges §10)."]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queries", help="dossier de photos de requête rangées par catégorie")
    ap.add_argument("--self", action="store_true", help="utilise les images du catalogue comme requêtes (leave-one-out)")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--level", choices=("category", "subcategory"), default="category", help="granularité de la « bonne réponse »")
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--out", help="écrit le rapport Markdown dans ce fichier")
    ap.add_argument("--json", help="écrit les résultats bruts dans ce fichier JSON")
    args = ap.parse_args(argv)

    from cbir import active as cbir_engine
    categories = categories_from_db(args.db, args.level)
    folder = args.queries or os.path.join(ROOT, "eval", "queries")
    has_folder = os.path.isdir(folder) and any(n != ".gitkeep" for n in os.listdir(folder))
    if args.self or not has_folder:
        if not args.self:
            print("Aucune photo dans %s : mode --self (images du catalogue, résultat optimiste)." % folder, file=sys.stderr)
        queries, mode = queries_from_catalogue(args.db, args.level), "catalogue (leave-one-out)"
    else:
        queries, mode = queries_from_folder(folder, args.level, args.db), "photos de requête (%s)" % os.path.relpath(folder, ROOT)
    mode += ", niveau " + ("sous-catégorie" if args.level == "subcategory" else "catégorie")
    if not queries:
        raise SystemExit("Aucune requête à évaluer.")
    result = evaluate(cbir_engine.search_similar, queries, categories, args.top_k)
    report = render_report(result, cbir_engine.engine().__name__, getattr(cbir_engine.engine(), "IS_STUB", False), mode, args.top_k)
    print(report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    main()
