"""Catalogue : accueil, catégories (sous-catégories, couleurs), marques, fiche produit (similaires visuels, avis, alerte stock),
comparateur et favoris."""
import os

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from blueprints.auth import current_user, login_required
from colors import COLORS
from config import CATEGORIES, COMPARE_MAX, PER_PAGE, SIMILAR_K
from db import FLASH_ACTIVE, discount_pct, get_db, paginate, query_products

bp = Blueprint("catalog", __name__)


@bp.route("/dataset/<path:filename>")
def dataset_file(filename):
    return send_from_directory(current_app.config["DATASET_DIR"], filename)


@bp.route("/")
def home():
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM products WHERE active = 1").fetchone()[0]
    suggestions = query_products(order="random", limit=8)           # EF-01 : produits aléatoires
    flash_deals = query_products(FLASH_ACTIVE, order="discount", limit=4)          # B10 : seulement les offres en cours
    flash_end = None
    if flash_deals:                                                              # le compte à rebours vise la plus proche fin d'offre
        first = db.execute("SELECT MIN(flash_end) FROM products p WHERE " + FLASH_ACTIVE).fetchone()[0]
        flash_end = first.replace(" ", "T") + "Z"
    max_discount = max([discount_pct(p) for p in query_products("p.old_price IS NOT NULL")] or [0])
    covers = {}
    for cat in CATEGORIES:
        row = db.execute("SELECT image_path FROM products WHERE category = ? AND active = 1 ORDER BY id LIMIT 1", (cat,)).fetchone()
        covers[cat] = row["image_path"] if row else None
    recent_ids = session.get("recent", [])
    recent = []
    if recent_ids:
        marks = ",".join("?" * len(recent_ids))
        by_id = {p["id"]: p for p in query_products("p.id IN (%s)" % marks, recent_ids)}
        recent = [by_id[i] for i in recent_ids if i in by_id][:4]
    return render_template("index.html", total=total, suggestions=suggestions, flash_deals=flash_deals, flash_end=flash_end,
                           max_discount=max_discount, covers=covers, recent=recent)


@bp.route("/category/<slug>")
def category(slug):
    special = {"nouveautes": ("Nouveautés", "1=1", "new"),
               "bons-plans": ("Bons plans", "p.old_price IS NOT NULL", "discount")}
    if slug in special:
        title, where, order = special[slug]
        params = ()
    elif slug in CATEGORIES:
        title, where, order, params = slug, "p.category = ?", "id", (slug,)
    else:
        abort(404)
    db = get_db()
    sub, color = request.args.get("sub", "").strip(), request.args.get("color", "").strip()
    subs = db.execute("SELECT subcategory, COUNT(*) AS n FROM products p WHERE " + where + " AND subcategory IS NOT NULL "
                      "GROUP BY subcategory ORDER BY n DESC, subcategory", params).fetchall()
    if sub:                                                   # sous-catégorie et couleur : filtres côté serveur (toutes les pages)
        where, params = where + " AND p.subcategory = ?", tuple(params) + (sub,)
    if color in COLORS:
        where, params = where + " AND p.color = ?", tuple(params) + (color,)
    items, page, pages, total = paginate(where, params, order, request.args.get("page", 1, type=int), PER_PAGE)   # A14
    return render_template("results.html", items=[(p, None) for p in items], q="", mode="category",
                           title=title, page=page, pages=pages, subs=subs, sub=sub, color=color, colors=COLORS,
                           heading="%d produit%s" % (total, "s" if total > 1 else ""))


@bp.route("/brand/<path:name>")
def brand(name):
    """Page d'une marque : tous ses produits."""
    items, page, pages, total = paginate("p.brand = ?", (name,), "id", request.args.get("page", 1, type=int), PER_PAGE)
    if not total:
        abort(404)
    return render_template("results.html", items=[(p, None) for p in items], q="", mode="category", title="Marque " + name,
                           page=page, pages=pages, brand_name=name, heading="%d produit%s" % (total, "s" if total > 1 else ""))


# ----------------------------------------------------------------- fiche produit (EF-09)
@bp.route("/product/<int:pid>")
def product(pid):
    rows = query_products("p.id = ?", (pid,))
    if not rows:
        abort(404)
    p = rows[0]
    db = get_db()
    reviews = db.execute("""SELECT r.*, u.name AS author,
                                   EXISTS (SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id
                                           WHERE o.user_id = r.user_id AND oi.product_id = r.product_id
                                             AND o.status NOT IN ('Annulée', 'Retournée')) AS verified,
                                   (SELECT COUNT(*) FROM review_votes v WHERE v.review_id = r.id) AS helpful
                            FROM reviews r JOIN users u ON u.id = r.user_id
                            WHERE r.product_id = ? ORDER BY helpful DESC, r.created_at DESC""", (pid,)).fetchall()
    similar, similar_visual = visual_similar(p)
    recent = [i for i in session.get("recent", []) if i != pid]
    session["recent"] = ([pid] + recent)[:8]
    user = current_user()
    alert = bool(user and db.execute("SELECT 1 FROM stock_alerts WHERE user_id = ? AND product_id = ? AND notified_at IS NULL",
                                     (user["id"], pid)).fetchone())
    return render_template("product.html", p=p, reviews=reviews, similar=similar, similar_visual=similar_visual, alert=alert,
                           voted=voted_reviews(user), in_compare=pid in session.get("compare", []))


def visual_similar(p):
    """« Dans le même univers » : produits visuellement proches via le moteur CBIR (en stock, sans le produit lui-même).
    Repli sur 4 produits de la même catégorie si le moteur échoue ou ne renvoie rien. Retourne ([(produit, score ou None)], visuel?)."""
    from blueprints import search as search_bp                       # le point d'appel au moteur (remplaçable dans les tests)
    try:
        path = os.path.join(current_app.config["DATASET_DIR"], p["image_path"].split("dataset/", 1)[-1])
        ranked = [(pid, s) for pid, s in search_bp.search_similar(path, top_k=SIMILAR_K + 12) if pid != p["id"]]
    except Exception:
        current_app.logger.exception("CBIR : produits similaires indisponibles pour le produit %s", p["id"])
        ranked = []
    if ranked:
        by_id = {x["id"]: x for x in query_products("p.id IN (%s) AND p.stock > 0" % ",".join("?" * len(ranked)), [i for i, _ in ranked])}
        found = [(by_id[i], s) for i, s in ranked if i in by_id][:SIMILAR_K]
        if found:
            return found, True
    fallback = query_products("p.category = ? AND p.id != ? AND p.stock > 0", (p["category"], p["id"]), order="random", limit=SIMILAR_K)
    return [(x, None) for x in fallback], False


def voted_reviews(user):
    if not user:
        return set()
    return {r[0] for r in get_db().execute("SELECT review_id FROM review_votes WHERE user_id = ?", (user["id"],))}


@bp.route("/product/<int:pid>/review", methods=["POST"])
@login_required
def add_review(pid):
    rating = request.form.get("rating", type=int)
    if rating not in range(1, 6) or not request.form.get("comment", "").strip():
        flash("Ajoutez une note et un commentaire.", "error")
        return redirect(url_for("catalog.product", pid=pid) + "#reviews")
    db, uid = get_db(), current_user()["id"]
    if not db.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        abort(404)
    already = db.execute("SELECT 1 FROM reviews WHERE user_id = ? AND product_id = ?", (uid, pid)).fetchone()
    # « upsert » : un seul avis par utilisateur et produit, un nouvel envoi met l'avis à jour
    db.execute("""INSERT INTO reviews (user_id, product_id, rating, title, comment) VALUES (?,?,?,?,?)
                  ON CONFLICT (user_id, product_id) DO UPDATE SET rating = excluded.rating,
                  title = excluded.title, comment = excluded.comment, created_at = CURRENT_TIMESTAMP""",
               (uid, pid, rating, request.form.get("title", "").strip()[:80],
                request.form.get("comment", "").strip()[:600]))
    db.commit()
    flash("Votre avis a été mis à jour." if already else "Merci pour votre avis !", "ok")
    return redirect(url_for("catalog.product", pid=pid) + "#reviews")


# ----------------------------------------------------------------- favoris
@bp.route("/favorite/<int:pid>", methods=["POST"])
@login_required
def toggle_favorite(pid):
    db, uid = get_db(), current_user()["id"]
    if not db.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        abort(404)
    if db.execute("SELECT 1 FROM favorites WHERE user_id=? AND product_id=?", (uid, pid)).fetchone():
        db.execute("DELETE FROM favorites WHERE user_id=? AND product_id=?", (uid, pid))
        liked = False
    else:
        db.execute("INSERT INTO favorites (user_id, product_id) VALUES (?,?)", (uid, pid))
        liked = True
    db.commit()
    return jsonify(liked=liked)


@bp.route("/favorites")
@login_required
def favorites():
    items = query_products("p.id IN (SELECT product_id FROM favorites WHERE user_id = ?)",
                           (current_user()["id"],))
    return render_template("favorites.html", items=items)


# ----------------------------------------------------------------- avis utile, alerte de retour en stock
@bp.route("/review/<int:rid>/helpful", methods=["POST"])
@login_required
def review_helpful(rid):
    db, uid = get_db(), current_user()["id"]
    review = db.execute("SELECT user_id, product_id FROM reviews WHERE id = ?", (rid,)).fetchone()
    if not review:
        abort(404)
    if review["user_id"] == uid:
        flash("Vous ne pouvez pas voter pour votre propre avis.", "error")
    elif db.execute("SELECT 1 FROM review_votes WHERE review_id = ? AND user_id = ?", (rid, uid)).fetchone():
        db.execute("DELETE FROM review_votes WHERE review_id = ? AND user_id = ?", (rid, uid))      # un second clic retire le vote
        db.commit()
    else:
        db.execute("INSERT INTO review_votes (review_id, user_id) VALUES (?,?)", (rid, uid))
        db.commit()
    return redirect(url_for("catalog.product", pid=review["product_id"]) + "#reviews")


@bp.route("/product/<int:pid>/alert", methods=["POST"])
@login_required
def stock_alert(pid):
    """« Prévenez-moi quand il sera de nouveau disponible » (produit en rupture) ; un second clic annule l'alerte."""
    db, uid = get_db(), current_user()["id"]
    p = db.execute("SELECT stock FROM products WHERE id = ?", (pid,)).fetchone()
    if not p:
        abort(404)
    if db.execute("SELECT 1 FROM stock_alerts WHERE user_id = ? AND product_id = ? AND notified_at IS NULL", (uid, pid)).fetchone():
        db.execute("DELETE FROM stock_alerts WHERE user_id = ? AND product_id = ?", (uid, pid))
        flash("Alerte supprimée.", "ok")
    elif p["stock"] > 0:
        flash("Ce produit est déjà disponible.", "error")
    else:
        db.execute("INSERT OR REPLACE INTO stock_alerts (user_id, product_id) VALUES (?, ?)", (uid, pid))
        flash("C'est noté : vous verrez ce produit dans « Mon compte » dès son retour en stock.", "ok")
    db.commit()
    return redirect(url_for("catalog.product", pid=pid))


# ----------------------------------------------------------------- comparateur (jusqu'à COMPARE_MAX produits, en session)
@bp.route("/compare/toggle/<int:pid>", methods=["POST"])
def compare_toggle(pid):
    if not get_db().execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        abort(404)
    ids, ajax = list(session.get("compare", [])), request.headers.get("X-Requested-With") == "fetch"
    if pid in ids:
        ids.remove(pid)
    elif len(ids) >= COMPARE_MAX:
        msg = "Vous pouvez comparer %d produits au maximum." % COMPARE_MAX
        if ajax:
            return jsonify(error=msg, count=len(ids)), 409
        flash(msg, "error")
        return redirect(request.referrer or url_for("catalog.compare"))
    else:
        ids.append(pid)
    session["compare"] = ids
    if ajax:
        return jsonify(count=len(ids), added=pid in ids)
    return redirect(request.referrer or url_for("catalog.compare"))


@bp.route("/compare/clear", methods=["POST"])
def compare_clear():
    session.pop("compare", None)
    return redirect(url_for("catalog.compare"))


@bp.route("/compare")
def compare():
    ids = session.get("compare", [])
    by_id = {p["id"]: p for p in query_products("p.id IN (%s)" % ",".join("?" * len(ids)), ids)} if ids else {}
    return render_template("compare.html", items=[by_id[i] for i in ids if i in by_id])
