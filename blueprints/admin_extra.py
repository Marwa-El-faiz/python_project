"""Administration (suite) : analytique, recherche par image, rapports, stock, clients, avis, équipe, réglages, moteur CBIR."""
import csv
import io
import os
import re
import sqlite3
from datetime import date

from flask import Response, abort, current_app, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

import analytics
import settings
from blueprints.admin import bp, log_action
from blueprints.auth import admin_required, current_user
from cbir import active as cbir_active
from checkout import log_stock
from config import ADMIN_PER_PAGE
from db import audit, get_db

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def csv_response(name, header, rows):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(header)
    w.writerows(rows)
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=%s" % name})


def period():
    days = request.args.get("days", "30")
    return (days if days in analytics.PERIODS else "30")


def page_of(total):
    pages = max(1, -(-total // ADMIN_PER_PAGE))
    return min(max(1, request.args.get("page", 1, type=int)), pages), pages


# ============================================================================ analytique
@bp.route("/analytics")
@admin_required
def analytics_page():
    db, days = get_db(), period()
    since = analytics.since_of(days)
    data = dict(series=analytics.sales_by_day(db, days), categories=analytics.by_category(db, since),
                subcategories=analytics.by_subcategory(db, since), top=analytics.top_products(db, since),
                cities=analytics.by_city(db, since), payments=analytics.by_payment(db, since),
                cancel=analytics.cancellations(db, since), totals=analytics.period_totals(db, since))
    export = request.args.get("export")
    if export == "sales":
        return csv_response("ventes_par_jour.csv", ["jour", "chiffre_affaires", "commandes"], [(r["day"], r["revenue"], r["orders"]) for r in data["series"]])
    if export == "products":
        return csv_response("meilleurs_produits.csv", ["id", "produit", "quantite", "chiffre_affaires"], [tuple(r) for r in analytics.top_products(db, since, 1000)])
    if export == "categories":
        return csv_response("ventes_par_categorie.csv", ["categorie", "quantite", "chiffre_affaires"], [tuple(r) for r in data["categories"]])
    return render_template("admin/analytics.html", days=days, periods=analytics.PERIODS, **data)


# ============================================================================ recherche par image
@bp.route("/search-stats")
@admin_required
def search_stats():
    db, days = get_db(), period()
    since = analytics.since_of(days)
    evaluation = None
    if request.args.get("eval"):
        evaluation = run_evaluation(db, request.args.get("n", 40, type=int))
    return render_template("admin/search_stats.html", days=days, periods=analytics.PERIODS, s=analytics.search_stats(db, since),
                           bad=analytics.badly_rated(db), prec=analytics.feedback_precision(db), evaluation=evaluation,
                           engine=cbir_active.engine_label())


def run_evaluation(db, n):
    """Évaluation express depuis l'interface : chaque produit de l'échantillon sert de requête (lui-même exclu) ; un résultat est
    « bon » s'il a la même sous-catégorie (à défaut la même catégorie). Precision@1/@5 et MRR sur n produits (5 à 200)."""
    import os
    n = max(5, min(n or 40, 200))
    base = os.path.dirname(os.path.realpath(current_app.config["DATASET_DIR"]))
    rows = db.execute("SELECT id, category, subcategory, image_path FROM products WHERE active = 1 ORDER BY (id * 7919) % 1009 LIMIT ?", (n,)).fetchall()
    lab = {r["id"]: (r["category"], r["subcategory"]) for r in db.execute("SELECT id, category, subcategory FROM products")}
    p1 = p5 = mrr = used = 0
    for r in rows:
        path = os.path.join(base, r["image_path"])
        if not os.path.exists(path):
            continue
        try:
            ranked = [pid for pid, _ in cbir_active.search_similar(path, top_k=6) if pid != r["id"]][:5]
        except Exception:
            current_app.logger.exception("évaluation CBIR")
            continue
        good = [(lab.get(pid) == (r["category"], r["subcategory"])) if r["subcategory"] else (lab.get(pid, ("",))[0] == r["category"]) for pid in ranked]
        used += 1
        p1 += bool(good and good[0])
        p5 += (sum(good) / len(good)) if good else 0
        mrr += next((1 / (i + 1) for i, g in enumerate(good) if g), 0)
    if not used:
        return None
    return dict(n=used, p1=p1 / used * 100, p5=p5 / used * 100, mrr=mrr / used)


# ============================================================================ rapports
@bp.route("/reports")
@admin_required
def reports():
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        abort(404)
    return render_template("admin/reports.html", r=analytics.month_report(get_db(), month), month=month)


@bp.route("/orders/<int:oid>/print/<doc>")
@admin_required
def order_print(oid, doc):
    """Bon de livraison ou facture imprimable (la page se lance dans le navigateur : Ctrl+P -> PDF)."""
    if doc not in ("delivery", "invoice"):
        abort(404)
    db = get_db()
    order = db.execute("SELECT o.*, u.email FROM orders o JOIN users u ON u.id = o.user_id WHERE o.id = ?", (oid,)).fetchone()
    if not order:
        abort(404)
    items = db.execute("""SELECT oi.quantity, oi.unit_price, p.name FROM order_items oi JOIN products p ON p.id = oi.product_id
                          WHERE oi.order_id = ? ORDER BY oi.id""", (oid,)).fetchall()
    return render_template("admin/print_order.html", order=order, items=items, doc=doc)


# ============================================================================ stock
@bp.route("/stock", methods=["GET", "POST"])
@admin_required
def stock():
    db = get_db()
    low = settings.load(db)["low_stock"]
    if request.method == "POST":
        pid, qty = request.form.get("product_id", type=int), request.form.get("quantity", type=int)
        note = request.form.get("note", "").strip()[:100]
        row = db.execute("SELECT name FROM products WHERE id = ?", (pid,)).fetchone()
        if not row or not qty or not -100000 <= qty <= 100000:
            flash("Produit ou quantité invalide.", "error")
        elif db.execute("SELECT stock + ? FROM products WHERE id = ?", (qty, pid)).fetchone()[0] < 0:
            flash("Le stock ne peut pas devenir négatif.", "error")
        else:
            db.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (qty, pid))
            log_stock(db, pid, qty, "Réapprovisionnement" + (" : " + note if note else ""), current_user()["email"])
            if qty > 0:
                from checkout import notify_back_in_stock
                notify_back_in_stock(db, pid)
            db.commit()
            log_action("stock produit %d : %+d", pid, qty)
            flash("Stock de « %s » mis à jour (%+d)." % (row["name"], qty), "ok")
        return redirect(url_for("admin.stock", filter=request.form.get("filter", "")))
    flt = request.args.get("filter", "")
    where = {"out": "stock = 0", "low": "stock > 0 AND stock <= %d" % low}.get(flt, "1=1")
    page, pages = page_of(db.execute("SELECT COUNT(*) FROM products WHERE active = 1 AND " + where).fetchone()[0])
    items = db.execute("SELECT id, name, stock, category FROM products WHERE active = 1 AND " + where + " ORDER BY stock, id LIMIT ? OFFSET ?",
                       (ADMIN_PER_PAGE, (page - 1) * ADMIN_PER_PAGE)).fetchall()
    moves = db.execute("""SELECT m.*, p.name FROM stock_movements m JOIN products p ON p.id = m.product_id
                          ORDER BY m.id DESC LIMIT 40""").fetchall()
    return render_template("admin/stock.html", items=items, moves=moves, flt=flt, low=low, page=page, pages=pages)


# ============================================================================ clients
@bp.route("/customers")
@admin_required
def customers():
    db, q = get_db(), request.args.get("q", "").strip()[:80]
    like = "%" + q + "%"
    where, params = ("AND (u.name LIKE ? OR u.email LIKE ?)", [like, like]) if q else ("", [])
    total = db.execute("SELECT COUNT(*) FROM users u WHERE u.is_admin = 0 " + where, params).fetchone()[0]
    page, pages = page_of(total)
    rows = db.execute("""SELECT u.id, u.name, u.email, u.is_active, u.created_at, u.last_login,
                                (SELECT COUNT(*) FROM orders o WHERE o.user_id = u.id) AS n_orders,
                                (SELECT COALESCE(SUM(total), 0) FROM orders o WHERE o.user_id = u.id AND o.status NOT IN ('Annulée','Retournée')) AS spent
                         FROM users u WHERE u.is_admin = 0 """ + where + " ORDER BY u.id DESC LIMIT ? OFFSET ?",
                      params + [ADMIN_PER_PAGE, (page - 1) * ADMIN_PER_PAGE]).fetchall()
    if request.args.get("export") == "csv":
        return csv_response("clients.csv", ["id", "nom", "email", "inscrit", "commandes", "depense", "actif"],
                            [(r["id"], r["name"], r["email"], r["created_at"], r["n_orders"], r["spent"], r["is_active"]) for r in rows])
    return render_template("admin/customers.html", rows=rows, q=q, total=total, page=page, pages=pages)


@bp.route("/customers/<int:uid>")
@admin_required
def customer(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id = ? AND is_admin = 0", (uid,)).fetchone()
    if not u:
        abort(404)
    orders = db.execute("SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 50", (uid,)).fetchall()
    reviews = db.execute("SELECT r.*, p.name FROM reviews r JOIN products p ON p.id = r.product_id WHERE r.user_id = ? ORDER BY r.id DESC", (uid,)).fetchall()
    messages = db.execute("SELECT * FROM contact_messages WHERE email = ? ORDER BY id DESC", (u["email"],)).fetchall()
    return render_template("admin/customer.html", u=u, orders=orders, reviews=reviews, messages=messages)


@bp.route("/customers/<int:uid>/active", methods=["POST"])
@admin_required(super_only=True)
def customer_active(uid):
    db = get_db()
    u = db.execute("SELECT email, is_active FROM users WHERE id = ? AND is_admin = 0", (uid,)).fetchone()
    if not u:
        abort(404)
    db.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if u["is_active"] else 1, uid))
    db.commit()
    log_action("client %s %s", u["email"], "désactivé" if u["is_active"] else "réactivé")
    flash("Compte %s." % ("désactivé" if u["is_active"] else "réactivé"), "ok")
    return redirect(request.referrer or url_for("admin.customers"))


# ============================================================================ avis
@bp.route("/reviews")
@admin_required
def reviews():
    db, rating = get_db(), request.args.get("rating", type=int)
    where, params = ("WHERE r.rating <= ?", [rating]) if rating in (1, 2, 3) else ("", [])
    total = db.execute("SELECT COUNT(*) FROM reviews r " + where, params).fetchone()[0]
    page, pages = page_of(total)
    rows = db.execute("""SELECT r.*, u.name AS author, p.name AS product FROM reviews r JOIN users u ON u.id = r.user_id
                         JOIN products p ON p.id = r.product_id """ + where + " ORDER BY r.id DESC LIMIT ? OFFSET ?",
                      params + [ADMIN_PER_PAGE, (page - 1) * ADMIN_PER_PAGE]).fetchall()
    return render_template("admin/reviews.html", rows=rows, rating=rating, total=total, page=page, pages=pages)


@bp.route("/reviews/<int:rid>/delete", methods=["POST"])
@admin_required
def review_delete(rid):
    db = get_db()
    if db.execute("DELETE FROM reviews WHERE id = ?", (rid,)).rowcount:
        db.commit()
        log_action("avis %d supprimé (modération)", rid)
        flash("Avis supprimé.", "ok")
    return redirect(request.referrer or url_for("admin.reviews"))


# ============================================================================ équipe (rôles)
@bp.route("/users/new", methods=["POST"])
@admin_required(super_only=True)
def user_new():
    f = request.form
    name, email, role, pw = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("role"), f.get("password", "")
    db = get_db()
    if not name or not EMAIL.match(email) or role not in ("super", "manager") or len(pw) < 8:
        flash("Nom, e-mail valide, rôle et mot de passe de 8 caractères minimum sont obligatoires.", "error")
    elif db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        flash("Un compte existe déjà avec cet e-mail.", "error")
    else:
        db.execute("INSERT INTO users (name, email, password_hash, is_admin, admin_role) VALUES (?,?,?,1,?)",
                   (name, email, generate_password_hash(pw), role))
        db.commit()
        log_action("compte %s créé (%s)", email, "super-administrateur" if role == "super" else "gestionnaire")
        flash("Compte créé.", "ok")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:uid>/active", methods=["POST"])
@admin_required(super_only=True)
def user_active(uid):
    db = get_db()
    u = db.execute("SELECT email, is_active FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        abort(404)
    if uid == current_user()["id"]:
        flash("Vous ne pouvez pas désactiver votre propre compte.", "error")
    else:
        db.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if u["is_active"] else 1, uid))
        db.commit()
        log_action("compte %s %s", u["email"], "désactivé" if u["is_active"] else "réactivé")
        flash("Compte mis à jour.", "ok")
    return redirect(url_for("admin.users"))


# ============================================================================ réglages
@bp.route("/settings", methods=["GET", "POST"])
@admin_required(super_only=True)
def settings_page():
    db, errors = get_db(), []
    if request.method == "POST":
        new = {}
        for key in settings.SPEC:
            value, error = settings.coerce(key, request.form.get(key, ""))
            (errors.append(error) if error else new.__setitem__(key, value))
        if not errors:
            before = settings.load(db)
            for key, value in new.items():
                settings.save(db, key, value)
            db.commit()
            changed = ", ".join("%s: %s → %s" % (k, before[k], v) for k, v in new.items() if before[k] != v)
            log_action("réglages modifiés (%s)", changed or "aucun changement")
            flash("Réglages enregistrés.", "ok")
            return redirect(url_for("admin.settings_page"))
    return render_template("admin/settings.html", spec=settings.SPEC, values=settings.load(db) if not errors else request.form, errors=errors), (400 if errors else 200)


# ============================================================================ moteur de recherche par image
@bp.route("/cbir", methods=["GET", "POST"])
@admin_required(super_only=True)
def cbir():
    db, eng = get_db(), cbir_active.engine()
    if request.method == "POST":
        rebuild = getattr(eng, "rebuild", None)
        if rebuild is None:
            flash("Ce moteur n'a pas de fonction rebuild : réindexation impossible depuis l'interface (voir cbir/baseline_engine.py).", "error")
        else:
            try:
                done, missing = rebuild(current_app.config["DB_PATH"], os.path.dirname(os.path.realpath(current_app.config["DATASET_DIR"])))
                log_action("réindexation CBIR : %d produits indexés, %d images introuvables", done, len(missing))
                flash("Réindexation terminée : %d produits indexés, %d image(s) introuvable(s)." % (done, len(missing)), "ok" if not missing else "error")
            except Exception:
                current_app.logger.exception("réindexation CBIR")
                flash("La réindexation a échoué (voir logs/vistora.log).", "error")
        return redirect(url_for("admin.cbir"))
    size = getattr(eng, "size", None)
    return render_template("admin/cbir.html", label=cbir_active.engine_label(), stub=getattr(eng, "IS_STUB", False),
                           indexed=size() if size else None, products=db.execute("SELECT COUNT(*) FROM products").fetchone()[0],
                           can_rebuild=hasattr(eng, "rebuild"))
