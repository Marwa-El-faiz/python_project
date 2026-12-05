"""Recherche par texte et/ou par image : suggestions, correction de frappe, retour utilisateur, historique des recherches photo."""
import difflib
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
import uuid

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for

from blueprints.auth import current_user, login_required
import settings
from config import RECENT_SEARCHES_MAX, SUGGEST_MAX

from cbir import active as cbir_active   # moteur choisi par VISTORA_ENGINE (baseline par défaut ; cbir_engine = Meriem)
from config import PER_PAGE, TOP_K
from db import get_db, paginate, query_products
from ranking import filter_ranked
from validators import validate_image

bp = Blueprint("search", __name__)


def search_similar(image_path, top_k=10):
    """Point d'appel unique vers le moteur CBIR actif (les tests le remplacent par un faux déterministe)."""
    return cbir_active.search_similar(image_path, top_k=top_k)


def text_where(q):
    like = "%" + q.replace("%", "").replace("_", "") + "%"
    return ("(p.name LIKE ? OR p.brand LIKE ? OR p.category LIKE ? OR p.description LIKE ? OR p.subcategory LIKE ? OR p.color LIKE ?)",
            [like] * 6)


def visual_results(ranked, q):
    """Produits correspondant à [(id, score), ...] (le texte éventuel filtre, l'image classe). Retourne (items, mode).
    Les produits en rupture sont écartés (VISTORA_VISUAL_IN_STOCK_ONLY, actif par défaut)."""
    ids = [pid for pid, _ in ranked]
    if not ids:
        return [], "image"
    where, params, mode = "p.id IN (%s)" % ",".join("?" * len(ids)), list(ids), "image"
    if current_app.config.get("VISUAL_IN_STOCK_ONLY", True):
        where += " AND p.stock > 0"
    if q:                                               # texte + image : le texte filtre, l'image classe
        tw, tp = text_where(q)
        where, params, mode = where + " AND " + tw, params + tp, "both"
    by_id = {p["id"]: p for p in query_products(where, params)}
    return [(by_id[pid], s) for pid, s in ranked if pid in by_id], mode


def render_results(items, q, mode, page=1, pages=1, total=None, **extra):
    total = len(items) if total is None else total
    return render_template("results.html", items=items, q=q, mode=mode, page=page, pages=pages,
                           heading=("%d produit%s trouvé%s" % (total, "s" if total > 1 else "", "s" if total > 1 else "")), **extra)


# ----------------------------------------------------------------------------- vocabulaire : suggestions et « vouliez-vous dire »
def fold(text):
    """Minuscules sans accents : « Électronique » -> « electronique »."""
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def vocabulary():
    """Mots utiles du catalogue : noms de produits (mot à mot), marques, catégories, sous-catégories, couleurs."""
    db = get_db()
    words = {}
    for sql in ("SELECT name FROM products", "SELECT DISTINCT brand FROM products WHERE brand IS NOT NULL",
                "SELECT DISTINCT category FROM products", "SELECT DISTINCT subcategory FROM products WHERE subcategory IS NOT NULL",
                "SELECT DISTINCT color FROM products WHERE color IS NOT NULL"):
        for (value,) in db.execute(sql):
            for w in re.findall(r"[\w'’-]+", value):
                if len(w) >= 3:
                    words.setdefault(fold(w), w)
    return words


def did_you_mean(q):
    """Corrige un mot mal écrit (« chausure » -> « Chaussures ») ; None si rien de proche ou si la requête est déjà correcte."""
    words = vocabulary()
    parts, changed = [], False
    for token in q.split():
        key = fold(token)
        if key in words or len(key) < 4:
            parts.append(token)
            continue
        close = difflib.get_close_matches(key, list(words), n=1, cutoff=0.72)
        if close:
            parts.append(words[close[0]])
            changed = True
        else:
            parts.append(token)
    return " ".join(parts) if changed else None


@bp.route("/suggest")
def suggest():
    """Suggestions pendant la frappe (JSON) ; sans texte : les recherches récentes de la session."""
    q = (request.args.get("q") or "").strip()[:60]
    if not q:
        return jsonify(recent=session.get("recent_q", []), items=[])
    like = "%" + q.replace("%", "").replace("_", "") + "%"
    db, items, seen = get_db(), [], set()

    def add(kind, label, url):
        if label.lower() not in seen and len(items) < SUGGEST_MAX:
            seen.add(label.lower())
            items.append({"type": kind, "label": label, "url": url})

    for (c,) in db.execute("SELECT DISTINCT category FROM products WHERE category LIKE ? LIMIT 3", (like,)):
        add("Catégorie", c, url_for("catalog.category", slug=c))
    for c, sub in db.execute("SELECT DISTINCT category, subcategory FROM products WHERE subcategory LIKE ? LIMIT 4", (like,)):
        add("Rayon", sub, url_for("catalog.category", slug=c, sub=sub))
    for (b,) in db.execute("SELECT DISTINCT brand FROM products WHERE brand LIKE ? LIMIT 3", (like,)):
        add("Marque", b, url_for("catalog.brand", name=b))
    for pid, name in db.execute("SELECT id, name FROM products WHERE name LIKE ? ORDER BY stock > 0 DESC, id LIMIT 6", (like,)):
        add("Produit", name, url_for("catalog.product", pid=pid))
    out = {"items": items, "recent": []}
    if not items:
        fixed = did_you_mean(q)
        if fixed:
            out["did_you_mean"] = fixed
    return jsonify(out)


def remember_query(q):
    recent = [x for x in session.get("recent_q", []) if x.lower() != q.lower()]
    session["recent_q"] = ([q] + recent)[:RECENT_SEARCHES_MAX]


# ----------------------------------------------------------------------------- retour utilisateur sur les résultats visuels
def voter_id():
    user = current_user()
    if user:
        return "u%d" % user["id"]
    if "anon" not in session:
        session["anon"] = secrets.token_hex(8)
    return "a" + session["anon"]


def query_hash(q, ranked):
    """Empreinte de la recherche (texte + identifiants des résultats) : jamais la photo."""
    raw = json.dumps([q, [pid for pid, _ in ranked]])
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


@bp.route("/search/feedback", methods=["POST"])
def search_feedback():
    """« Pertinent » (+1) / « Pas pertinent » (−1) sur un résultat de la recherche visuelle courante. Un vote par résultat et par recherche."""
    saved = session.get("visual")
    pid, vote = request.form.get("product_id", type=int), request.form.get("vote", type=int)
    if not saved or vote not in (-1, 1) or pid not in [r[0] for r in saved["ranked"]]:
        return jsonify(error="Vote impossible : recherche expirée ou résultat inconnu."), 400
    ranked = [tuple(r) for r in saved["ranked"]]
    position = [p for p, _ in ranked].index(pid)           # v4 : on mémorise le RANG et le SCORE du résultat voté (Precision@K exacte)
    db = get_db()
    db.execute("""INSERT INTO search_feedback (voter, product_id, vote, query_hash, rank, score) VALUES (?,?,?,?,?,?)
                  ON CONFLICT (voter, product_id, query_hash) DO UPDATE SET vote = excluded.vote, created_at = CURRENT_TIMESTAMP""",
               (voter_id(), pid, vote, query_hash(saved["q"], ranked), position + 1, round(float(ranked[position][1]), 4)))
    db.commit()
    return jsonify(ok=True, vote=vote)


# ----------------------------------------------------------------------------- historique des recherches photo (résultats seulement)
HISTORY_KEEP = 20


SOURCES = ("upload", "camera", "crop")


def engine_name():
    """Nom du moteur CBIR actif (None si indisponible) : sert au suivi par moteur dans l'administration."""
    try:
        mod = cbir_active.engine()
        return str(getattr(mod, "NAME", mod.__name__))[:40]
    except Exception:
        return None


def log_search(user, q, ranked, kept, duration_ms, threshold_mode, source):
    """Journal des recherches photo (jamais la photo). Connecté : historique personnel ; anonyme : user_id et texte vides.
    Au-delà de HISTORY_KEEP, les anciennes lignes d'un client sont ANONYMISÉES (et non supprimées) : les mesures restent."""
    db = get_db()
    category = db.execute("SELECT category FROM products WHERE id = ?", (int(kept[0][0]),)).fetchone() if kept else None
    db.execute("""INSERT INTO visual_searches (user_id, q, ranked, duration_ms, top_score, result_count, top_category,
                                               engine, threshold_mode, source) VALUES (?,?,?,?,?,?,?,?,?,?)""",
               (user["id"] if user else None, q if user else "", json.dumps([[int(p), round(float(s), 4)] for p, s in kept]),
                int(duration_ms), round(float(max(s for _, s in ranked)), 4) if ranked else None, len(kept),
                category[0] if category else None, engine_name(), threshold_mode, source))
    if user:
        db.execute("""UPDATE visual_searches SET user_id = NULL, q = '' WHERE user_id = ? AND id NOT IN
                      (SELECT id FROM visual_searches WHERE user_id = ? ORDER BY id DESC LIMIT ?)""", (user["id"], user["id"], HISTORY_KEEP))
    db.commit()


@bp.route("/search/history")
@login_required
def history():
    rows = get_db().execute("SELECT * FROM visual_searches WHERE user_id = ? ORDER BY id DESC", (current_user()["id"],)).fetchall()
    entries = []
    for r in rows:
        ranked = json.loads(r["ranked"])
        top = query_products("p.id IN (%s)" % ",".join("?" * min(3, len(ranked))), [p for p, _ in ranked[:3]]) if ranked else []
        entries.append(dict(id=r["id"], q=r["q"], created_at=r["created_at"], n=len(ranked), top=top))
    return render_template("search_history.html", entries=entries)


@bp.route("/search/history/<int:hid>")
@login_required
def history_open(hid):
    row = get_db().execute("SELECT * FROM visual_searches WHERE id = ? AND user_id = ?", (hid, current_user()["id"])).fetchone()
    if not row:
        abort(404)
    session["visual"] = {"q": row["q"], "ranked": json.loads(row["ranked"])}
    return redirect(url_for("search.search", visual=1))


@bp.route("/search", methods=["GET", "POST"])
def search():
    # B12 — Post/Redirect/Get : l'image arrive en POST, on stocke en session uniquement les ids et les scores
    # (jamais la photo), puis on redirige vers GET /search?visual=1 qui se recharge sans renvoyer le formulaire.
    if request.method == "GET" and request.args.get("visual"):
        saved = session.get("visual")
        if not saved:
            flash("Cette recherche par image a expiré. Relancez-la avec votre photo.", "error")
            return redirect(url_for("catalog.home"))
        ranked = [tuple(r) for r in saved["ranked"]]
        items, mode = visual_results(ranked, saved["q"])
        votes = {r["product_id"]: r["vote"] for r in get_db().execute(
            "SELECT product_id, vote FROM search_feedback WHERE voter = ? AND query_hash = ?", (voter_id(), query_hash(saved["q"], ranked)))}
        return render_results(items, saved["q"], mode, feedback=True, votes=votes)

    q = (request.values.get("q") or "").strip()[:100]
    file = request.files.get("image")
    has_image = bool(file and file.filename)
    db = get_db()

    if db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:       # catalogue vide
        flash("Le catalogue est vide pour le moment.", "error")
        return redirect(url_for("catalog.home"))
    if not q and not has_image:
        flash("Saisissez un mot ou ajoutez une photo pour lancer la recherche.", "error")
        return redirect(url_for("catalog.home"))

    if has_image:
        img, error = validate_image(file)
        if error:
            flash(error, "error")
            return redirect(url_for("catalog.home"))
        tmp = os.path.join(current_app.config["UPLOAD_DIR"], uuid.uuid4().hex + ".jpg")
        try:
            img.convert("RGB").save(tmp, "JPEG", quality=90)   # ré-encodage : on ne garde jamais le fichier d'origine
            started = time.perf_counter()
            ranked = search_similar(tmp, top_k=TOP_K)          # [(product_id, score), ...]
            duration_ms = (time.perf_counter() - started) * 1000
        except Exception:                                      # moteur indisponible, modèle manquant…
            current_app.logger.exception("Erreur du moteur CBIR")
            flash("La recherche visuelle est momentanément indisponible. Réessayez plus tard.", "error")
            return redirect(url_for("catalog.home"))
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)                                  # la photo n'est jamais conservée
        cfg = current_app.config                                # A7 : seuil absolu ou relatif, réglable (environnement puis administration)
        conf = settings.load(get_db(), {"threshold_mode": cfg["THRESHOLD_MODE"], "min_score": cfg["MIN_SCORE"],
                                        "relative_ratio": cfg["RELATIVE_RATIO"]})
        kept = filter_ranked(ranked, conf["threshold_mode"], conf["min_score"], conf["relative_ratio"])
        session["visual"] = {"q": q, "ranked": [[int(pid), round(float(s), 4)] for pid, s in kept]}
        if not (current_user() and current_user()["is_admin"]):    # l'aperçu administrateur ne laisse pas de trace (ni historique, ni mesures)
            source = request.form.get("source", "upload")
            log_search(current_user(), q, ranked, kept, duration_ms, conf["threshold_mode"], source if source in SOURCES else "upload")
        return redirect(url_for("search.search", visual=1), code=303)

    where, params = text_where(q)
    found, page, pages, total = paginate(where, params, "id", request.args.get("page", 1, type=int), PER_PAGE)   # A14
    remember_query(q)
    return render_results([(p, None) for p in found], q, "text", page, pages, total,
                          suggestion=did_you_mean(q) if not found else None)
