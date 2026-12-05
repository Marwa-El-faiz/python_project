"""Espace administrateur : tableau de bord, produits (avec synchronisation des vecteurs CBIR), commandes, codes promo.

Tout est réservé aux comptes `is_admin` (voir auth.admin_required) ; les formulaires POST sont protégés par le jeton CSRF
global (core.py). Les actions importantes sont journalisées dans logs/vistora.log.
"""
import os
import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for

import analytics
import settings
from blueprints.auth import admin_required, admin_role, current_user
from blueprints.search import text_where
from cbir import active as cbir_active     # moteur actif : les hooks index_product / remove_product sont facultatifs
from checkout import admin_cancel, log_stock, decide_return, log_status, notify_back_in_stock, utc_now
from colors import dominant_color_of_file
from config import (ADMIN_PER_PAGE, ALL_STATUSES, BADGES, CATEGORIES, CATEGORY_DIRS, LOW_STOCK, MA_CITIES, ORDER_STATUSES,
                    PRODUCT_IMAGE_MAX_SIDE)
from db import audit, get_db, paginate, query_products
from validators import validate_image

bp = Blueprint("admin", __name__, url_prefix="/admin")

CODE = re.compile(r"^[A-Z0-9]{3,20}$")


# ============================================================================ utilitaires
def log_action(message, *args):
    """Journal applicatif (fichier) ET journal d'activité de l'administration (table audit_log, page /admin/audit)."""
    current_app.logger.info("[admin %s] " + message, current_user()["email"], *args)
    try:
        db = get_db()
        audit(db, current_user()["email"], message % args if args else message)
        db.commit()
    except sqlite3.Error:
        current_app.logger.exception("journal d'activité indisponible")


def parse_number(raw):
    """'12,5' -> 12.5 ; texte vide -> None ; texte invalide -> ValueError."""
    raw = (raw or "").strip().replace(",", ".").replace(" ", "")
    return float(raw) if raw else None


def plain_number(value):
    """189.0 -> '189' ; 99.9 -> '99,9' (pour réafficher un prix dans le formulaire)."""
    if value is None:
        return ""
    return ("%d" % value) if float(value) == int(value) else ("%g" % value).replace(".", ",")


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "produit"


def dataset_path(image_path):
    """Chemin disque d'une image « dataset/xxx/yyy.jpg » ; None si ce chemin sort du dossier dataset (jamais supprimé)."""
    root = os.path.realpath(current_app.config["DATASET_DIR"])
    full = os.path.realpath(os.path.join(root, image_path.split("dataset/", 1)[-1]))
    return full if full.startswith(root + os.sep) else None


def save_product_image(img, name, category):
    """Réduit et ré-encode l'image en JPEG dans dataset/<catégorie>/ ; retourne le chemin relatif stocké en base."""
    folder = CATEGORY_DIRS[category]
    target_dir = os.path.join(current_app.config["DATASET_DIR"], folder)
    os.makedirs(target_dir, exist_ok=True)
    filename = "%s-%s.jpg" % (slugify(name), uuid.uuid4().hex[:6])
    img = img.convert("RGB")
    img.thumbnail((PRODUCT_IMAGE_MAX_SIDE, PRODUCT_IMAGE_MAX_SIDE))
    img.save(os.path.join(target_dir, filename), "JPEG", quality=90)
    return "dataset/%s/%s" % (folder, filename)


def remove_image_if_unused(db, image_path):
    """Supprime le fichier d'une image que plus aucun produit n'utilise (et seulement s'il est dans dataset/)."""
    if db.execute("SELECT 1 FROM products WHERE image_path = ?", (image_path,)).fetchone():
        return
    full = dataset_path(image_path)
    if full and os.path.isfile(full):
        os.remove(full)


def sync_index(product_id, image_path):
    """Calcule le vecteur CBIR du produit (index_product de Meriem). Retourne un message d'avertissement, ou None si tout va bien.
    Un échec n'empêche pas l'enregistrement du produit : il est signalé à l'administrateur."""
    hook = getattr(cbir_active.engine(), "index_product", None)
    if hook is None:
        return ("Le moteur CBIR n'a pas de fonction index_product : le vecteur de ce produit n'a pas été calculé "
                "(à relancer côté Meriem).")
    try:
        hook(product_id, dataset_path(image_path))
    except Exception:
        current_app.logger.exception("CBIR : échec de index_product(%s)", product_id)
        return "Le produit est enregistré, mais son vecteur CBIR n'a pas pu être calculé (voir logs/vistora.log)."
    return None


def drop_index(product_id):
    hook = getattr(cbir_active.engine(), "remove_product", None)
    if hook is None:
        return "Le moteur CBIR n'a pas de fonction remove_product : pensez à retirer ce produit de ses vecteurs."
    try:
        hook(product_id)
    except Exception:
        current_app.logger.exception("CBIR : échec de remove_product(%s)", product_id)
        return "Produit supprimé, mais son vecteur CBIR n'a pas pu être retiré (voir logs/vistora.log)."
    return None


# ============================================================================ tableau de bord
@bp.route("/")
@admin_required
def dashboard():
    """Page rendue côté serveur avec les données initiales (pas de page vide), ensuite actualisée par /admin/api/dashboard.
    Période et comparaison viennent de l'URL (?range=30&compare=prev) ; une valeur invalide revient au défaut."""
    from blueprints.admin_api import dashboard_payload
    days = request.args.get("range", "30")
    days = int(days) if days in [str(r) for r in analytics.DASH_RANGES] else 30
    compare = request.args.get("compare", "none")
    compare = compare if compare in analytics.COMPARE_MODES else "none"
    return render_template("admin/dashboard.html", dash=dashboard_payload(get_db(), days, compare), days=days, compare=compare)


# ============================================================================ produits
@bp.route("/products")
@admin_required
def products():
    """Liste filtrable (texte, catégorie, état) ; ?export=csv exporte le résultat complet du filtre."""
    q, cat, state = request.args.get("q", "").strip()[:100], request.args.get("category", ""), request.args.get("state", "")
    where, params = text_where(q) if q else ("", [])
    extra = {"archived": "p.active = 0", "active": "p.active = 1", "out": "p.active = 1 AND p.stock = 0",
             "low": "p.active = 1 AND p.stock > 0 AND p.stock <= %d" % settings.load(get_db())["low_stock"]}.get(state)
    if extra:
        where = (where + " AND " if where else "") + extra
    if cat in CATEGORIES:
        where, params = (where + " AND " if where else "") + "p.category = ?", params + [cat]
    if request.args.get("export") == "csv":
        from blueprints.admin_extra import csv_response
        rows = query_products(where, params, "id", archived=True)
        return csv_response("produits.csv", ["id", "nom", "categorie", "sous_categorie", "marque", "prix", "ancien_prix", "stock", "actif", "image"],
                            [(p["id"], p["name"], p["category"], p["subcategory"], p["brand"], p["price"], p["old_price"], p["stock"], p["active"], p["image_path"]) for p in rows])
    items, page, pages, total = paginate(where, params, "new", request.args.get("page", 1, type=int), ADMIN_PER_PAGE, archived=True)
    return render_template("admin/products.html", items=items, q=q, cat=cat, state=state, page=page, pages=pages, total=total,
                           low_limit=settings.load(get_db())["low_stock"], categories=CATEGORIES)


@bp.route("/products/bulk", methods=["POST"])
@admin_required
def products_bulk():
    """Actions groupées sur les produits cochés : archiver, réactiver, prix en %, stock fixé ou ajouté."""
    ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()][:500]
    action, raw = request.form.get("action", ""), request.form.get("value", "").strip().replace(",", ".")
    if not ids:
        flash("Cochez au moins un produit.", "error")
        return redirect(request.referrer or url_for("admin.products"))
    db, me, marks = get_db(), current_user()["email"], ",".join("?" * len(ids))
    try:
        if action in ("archive", "activate"):
            db.execute("UPDATE products SET active = ? WHERE id IN (%s)" % marks, [0 if action == "archive" else 1] + ids)
            message = "%d produit(s) %s." % (len(ids), "archivé(s)" if action == "archive" else "réactivé(s)")
        elif action == "price_pct":
            pct = float(raw)
            if not -90 <= pct <= 500:
                raise ValueError
            db.execute("UPDATE products SET price = MAX(1, ROUND(price * (1 + ? / 100.0))) WHERE id IN (%s)" % marks, [pct] + ids)
            message = "Prix de %d produit(s) modifiés de %+g %%." % (len(ids), pct)
        elif action in ("stock_set", "stock_add"):
            n = int(float(raw))
            for row in db.execute("SELECT id, stock FROM products WHERE id IN (%s)" % marks, ids).fetchall():
                new = n if action == "stock_set" else row["stock"] + n
                if new < 0 or new > 100000:
                    raise ValueError
                db.execute("UPDATE products SET stock = ? WHERE id = ?", (new, row["id"]))
                log_stock(db, row["id"], new - row["stock"], "Action groupée", me)
            message = "Stock de %d produit(s) mis à jour." % len(ids)
        else:
            flash("Action inconnue.", "error")
            return redirect(request.referrer or url_for("admin.products"))
    except ValueError:
        db.rollback()
        flash("Valeur invalide pour cette action.", "error")
        return redirect(request.referrer or url_for("admin.products"))
    db.commit()
    log_action("action groupée « %s » sur %d produit(s)", action, len(ids))
    flash(message, "ok")
    return redirect(request.referrer or url_for("admin.products"))


@bp.route("/products/<int:pid>/archive", methods=["POST"])
@admin_required
def product_archive(pid):
    product = get_product(pid)
    db = get_db()
    db.execute("UPDATE products SET active = ? WHERE id = ?", (0 if product["active"] else 1, pid))
    db.commit()
    log_action("produit %d %s", pid, "archivé" if product["active"] else "réactivé")
    flash("Produit %s." % ("archivé (retiré de la vitrine)" if product["active"] else "réactivé"), "ok")
    return redirect(request.referrer or url_for("admin.products"))


def read_product_form(form, existing=None):
    """Lit et contrôle le formulaire produit. Retourne (valeurs prêtes pour la base, valeurs à réafficher, erreurs)."""
    raw = {k: form.get(k, "").strip() for k in ("name", "category", "price", "old_price", "stock", "brand",
                                                "description", "badge", "flash_end")}
    errors = []
    if not 2 <= len(raw["name"]) <= 120:
        errors.append("Le nom doit faire entre 2 et 120 caractères.")
    if raw["category"] not in CATEGORIES:
        errors.append("Choisissez une catégorie de la liste.")
    price = old_price = None
    try:
        price = parse_number(raw["price"])
        if price is None or not 0 < price <= 1_000_000:
            raise ValueError
    except ValueError:
        errors.append("Indiquez un prix valide (supérieur à 0).")
    try:
        old_price = parse_number(raw["old_price"])
        if old_price is not None and (price is not None and old_price <= price):
            errors.append("L'ancien prix doit être supérieur au prix actuel (ou laissé vide).")
    except ValueError:
        errors.append("L'ancien prix n'est pas un nombre valide.")
    stock = None
    if raw["stock"].isdigit() and int(raw["stock"]) <= 100_000:
        stock = int(raw["stock"])
    else:
        errors.append("Le stock doit être un nombre entier positif ou nul.")
    if raw["badge"] and raw["badge"] not in BADGES:
        errors.append("Étiquette inconnue.")
    if len(raw["description"]) > 1000:
        errors.append("La description ne doit pas dépasser 1000 caractères.")
    flash_end = None
    if raw["flash_end"]:
        try:
            flash_end = datetime.strptime(raw["flash_end"], "%Y-%m-%dT%H:%M").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            errors.append("La date de fin de vente flash est invalide.")
        if flash_end and old_price is None:
            errors.append("Une vente flash a besoin d'un ancien prix (le prix barré).")
    values = {"name": raw["name"], "category": raw["category"], "price": price, "old_price": old_price, "stock": stock,
              "brand": raw["brand"][:80] or None, "description": raw["description"] or None, "badge": raw["badge"] or None,
              "flash_end": flash_end}
    if flash_end:                                  # stock de départ de l'offre : celui du moment où elle est (re)programmée
        same = existing is not None and existing["flash_end"] == flash_end and existing["flash_stock"] > 0
        values["flash_stock"] = existing["flash_stock"] if same else max(stock or 0, 1)
    else:
        values["flash_stock"] = 0
    return values, raw, errors


def form_image(existing):
    """Contrôle l'image envoyée. Retourne (image PIL ou None, erreur). Obligatoire à la création, facultative ensuite."""
    file = request.files.get("image")
    if file and file.filename:
        return validate_image(file)
    return None, (None if existing else "Ajoutez une photo du produit (JPG, PNG ou WEBP).")


def render_form(product, raw, errors, status=200):
    return render_template("admin/product_form.html", product=product, v=raw, errors=errors, categories=CATEGORIES,
                           badges=BADGES), status


@bp.route("/products/new", methods=["GET", "POST"])
@admin_required
def product_new():
    if request.method == "GET":
        return render_form(None, {"category": CATEGORIES[0], "stock": "0"}, [])
    values, raw, errors = read_product_form(request.form)
    img, image_error = form_image(None)
    if image_error:
        errors.append(image_error)
    if errors:
        return render_form(None, raw, errors, 400)
    db = get_db()
    image_path = save_product_image(img, values["name"], values["category"])
    try:
        cur = db.execute("""INSERT INTO products (name, category, price, old_price, image_path, brand, description, stock, badge,
                            flash_end, flash_stock) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (values["name"], values["category"], values["price"], values["old_price"], image_path, values["brand"],
                          values["description"], values["stock"], values["badge"], values["flash_end"], values["flash_stock"]))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        remove_image_if_unused(db, image_path)       # pas de fichier orphelin
        raise
    pid = cur.lastrowid
    log_action("produit %d créé (%s)", pid, values["name"])
    warning = sync_index(pid, image_path)
    flash("Produit « %s » créé." % values["name"], "ok")
    if warning:
        flash(warning, "error")
    return redirect(url_for("admin.products"))


def get_product(pid):
    row = get_db().execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if not row:
        abort(404)
    return row


@bp.route("/products/<int:pid>/edit", methods=["GET", "POST"])
@admin_required
def product_edit(pid):
    product = get_product(pid)
    if request.method == "GET":
        raw = {k: ("" if product[k] is None else product[k]) for k in ("name", "category", "price", "old_price", "stock",
                                                                        "brand", "description", "badge")}
        raw["price"], raw["old_price"] = plain_number(product["price"]), plain_number(product["old_price"])
        raw["flash_end"] = (product["flash_end"] or "").replace(" ", "T")[:16]
        return render_form(product, raw, [])
    values, raw, errors = read_product_form(request.form, product)
    img, image_error = form_image(product)
    if image_error:
        errors.append(image_error)
    if errors:
        return render_form(product, raw, errors, 400)
    db = get_db()
    image_path = save_product_image(img, values["name"], values["category"]) if img else product["image_path"]
    db.execute("""UPDATE products SET name=?, category=?, price=?, old_price=?, image_path=?, brand=?, description=?, stock=?,
                  badge=?, flash_end=?, flash_stock=? WHERE id=?""",
               (values["name"], values["category"], values["price"], values["old_price"], image_path, values["brand"],
                values["description"], values["stock"], values["badge"], values["flash_end"], values["flash_stock"], pid))
    log_stock(db, pid, values["stock"] - product["stock"], "Modification de la fiche", current_user()["email"])
    db.commit()
    log_action("produit %d modifié", pid)
    warning = None
    if img:                                           # nouvelle photo : nouveau vecteur, ancien fichier supprimé
        warning = sync_index(pid, image_path)
        remove_image_if_unused(db, product["image_path"])
    flash("Produit « %s » mis à jour." % values["name"], "ok")
    if warning:
        flash(warning, "error")
    return redirect(url_for("admin.products"))


@bp.route("/products/<int:pid>/delete", methods=["POST"])
@admin_required
def product_delete(pid):
    product = get_product(pid)
    db = get_db()
    if db.execute("SELECT 1 FROM order_items WHERE product_id = ?", (pid,)).fetchone():
        flash("« %s » figure dans des commandes : il ne peut pas être supprimé (l'historique en a besoin). "
              "Mettez son stock à 0 pour le retirer de la vente." % product["name"], "error")
        return redirect(url_for("admin.products"))
    db.execute("DELETE FROM products WHERE id = ?", (pid,))      # paniers, favoris et avis partent en cascade
    db.commit()
    log_action("produit %d supprimé (%s)", pid, product["name"])
    warning = drop_index(pid)
    remove_image_if_unused(db, product["image_path"])
    flash("Produit « %s » supprimé." % product["name"], "ok")
    if warning:
        flash(warning, "error")
    return redirect(url_for("admin.products"))


# ============================================================================ commandes
@bp.route("/orders")
@admin_required
def orders():
    """Liste filtrable : statut, recherche (n°, client, e-mail), dates, ville, paiement ; ?export=csv."""
    status = request.args.get("status", "")
    if status and status not in ALL_STATUSES:
        abort(404)
    q, start, end = request.args.get("q", "").strip()[:60], request.args.get("from", ""), request.args.get("to", "")
    city, pay = request.args.get("city", "").strip()[:40], request.args.get("pay", "")
    db = get_db()
    where, params = [], []
    if status:
        where.append("o.status = ?"); params.append(status)
    if q:
        num = re.sub(r"\D", "", q)
        where.append("(u.name LIKE ? OR u.email LIKE ? OR o.full_name LIKE ?" + (" OR o.id = ?" if num else "") + ")")
        params += ["%" + q + "%"] * 3 + ([int(num)] if num else [])
    for col, val in (("from", start), ("to", end)):
        if re.match(r"^\d{4}-\d{2}-\d{2}$", val):
            where.append("date(o.created_at) %s ?" % (">=" if col == "from" else "<=")); params.append(val)
    if city:
        where.append("o.city = ?"); params.append(city)
    if pay in ("card", "cod"):
        where.append("o.payment_method = ?"); params.append(pay)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    base = "FROM orders o JOIN users u ON u.id = o.user_id" + clause
    total = db.execute("SELECT COUNT(*) " + base, params).fetchone()[0]
    pages = max(1, -(-total // ADMIN_PER_PAGE))
    page = min(max(1, request.args.get("page", 1, type=int)), pages)
    cols = "SELECT o.*, u.name AS customer, (SELECT COALESCE(SUM(quantity), 0) FROM order_items WHERE order_id = o.id) AS n_items "
    if request.args.get("export") == "csv":
        from blueprints.admin_extra import csv_response
        return csv_response("commandes.csv", ["numero", "date", "client", "ville", "statut", "paiement", "total"],
                            [("VIS-%05d" % r["id"], r["created_at"], r["customer"], r["city"], r["status"], r["payment_method"], r["total"])
                             for r in db.execute(cols + base + " ORDER BY o.id DESC", params)])
    rows = db.execute(cols + base + " ORDER BY o.id DESC LIMIT ? OFFSET ?", params + [ADMIN_PER_PAGE, (page - 1) * ADMIN_PER_PAGE]).fetchall()
    return render_template("admin/orders.html", orders=rows, status=status, statuses=ALL_STATUSES, page=page, pages=pages, total=total,
                           f=dict(q=q, **{"from": start, "to": end}, city=city, pay=pay), cities=MA_CITIES)


def get_order(oid):
    db = get_db()
    order = db.execute("SELECT o.*, u.name AS customer, u.email FROM orders o JOIN users u ON u.id = o.user_id WHERE o.id = ?",
                       (oid,)).fetchone()
    if not order:
        abort(404)
    items = db.execute("""SELECT oi.quantity, oi.unit_price, p.id AS pid, p.name FROM order_items oi
                          JOIN products p ON p.id = oi.product_id WHERE oi.order_id = ? ORDER BY oi.id""", (oid,)).fetchall()
    return order, items


@bp.route("/orders/<int:oid>")
@admin_required
def order_detail(oid):
    order, items = get_order(oid)
    i = ORDER_STATUSES.index(order["status"]) if order["status"] in ORDER_STATUSES else 0
    next_status = ORDER_STATUSES[i + 1] if order["status"] in ORDER_STATUSES and i + 1 < len(ORDER_STATUSES) else None
    history = get_db().execute("SELECT * FROM order_history WHERE order_id = ? ORDER BY id", (oid,)).fetchall()
    return render_template("admin/order.html", order=order, items=items, statuses=ORDER_STATUSES, reached=i, next_status=next_status,
                           history=history, can_cancel=order["status"] in ("Confirmée", "Préparée", "Expédiée"))


@bp.route("/orders/<int:oid>/status", methods=["POST"])
@admin_required
def order_status(oid):
    order, _ = get_order(oid)
    i = ORDER_STATUSES.index(order["status"]) if order["status"] in ORDER_STATUSES else 0
    wanted = request.form.get("status")
    if order["status"] not in ORDER_STATUSES or i + 1 >= len(ORDER_STATUSES) or wanted != ORDER_STATUSES[i + 1]:      # on avance d'une étape à la fois, jamais en arrière
        flash("Changement de statut impossible : la commande est à « %s »." % order["status"], "error")
        return redirect(url_for("admin.order_detail", oid=oid))
    db = get_db()
    db.execute("UPDATE orders SET status = ?, delivered_at = CASE WHEN ? = 'Livrée' THEN ? ELSE delivered_at END "
               "WHERE id = ? AND status = ?", (wanted, wanted, utc_now(), oid, order["status"]))
    log_status(db, oid, wanted, current_user()["email"])
    db.commit()
    log_action("commande VIS-%05d : %s -> %s", oid, order["status"], wanted)
    flash("Commande VIS-%05d : %s." % (oid, wanted), "ok")
    return redirect(url_for("admin.order_detail", oid=oid))


@bp.route("/orders/<int:oid>/cancel", methods=["POST"])
@admin_required
def order_cancel(oid):
    get_order(oid)
    ok, message = admin_cancel(get_db(), oid, request.form.get("reason", ""), current_user()["email"])
    if ok:
        log_action("commande VIS-%05d annulée par l'administration", oid)
    flash(message, "ok" if ok else "error")
    return redirect(url_for("admin.order_detail", oid=oid))


@bp.route("/orders/<int:oid>/note", methods=["POST"])
@admin_required
def order_note(oid):
    get_order(oid)
    db = get_db()
    db.execute("UPDATE orders SET admin_note = ? WHERE id = ?", (request.form.get("note", "").strip()[:1000] or None, oid))
    db.commit()
    log_action("note interne de la commande VIS-%05d modifiée", oid)
    flash("Note enregistrée.", "ok")
    return redirect(url_for("admin.order_detail", oid=oid))


@bp.route("/orders/<int:oid>/return", methods=["POST"])
@admin_required
def order_return_decision(oid):
    """Accepte (stock remis, « Retournée ») ou refuse (retour à « Livrée ») une demande de retour."""
    accept = request.form.get("decision") == "accept"
    if decide_return(get_db(), oid, accept, current_user()["email"]):
        log_action("commande VIS-%05d : retour %s", oid, "accepté" if accept else "refusé")
        flash("Retour %s." % ("accepté, stock remis à disposition" if accept else "refusé"), "ok")
    else:
        flash("Aucune demande de retour en attente pour cette commande.", "error")
    return redirect(url_for("admin.order_detail", oid=oid))


# ============================================================================ utilisateurs, messages, journal, retours des recherches
@bp.route("/users")
@admin_required(super_only=True)
def users():
    rows = get_db().execute("""SELECT u.id, u.name, u.email, u.is_admin, u.admin_role, u.is_active, u.last_login, u.created_at,
                                      (SELECT COUNT(*) FROM orders o WHERE o.user_id = u.id) AS n_orders
                               FROM users u ORDER BY u.is_admin DESC, u.id""").fetchall()
    return render_template("admin/users.html", rows=rows)


ROLE_LABELS = {"client": "client", "manager": "gestionnaire", "super": "super-administrateur"}


@bp.route("/users/<int:uid>/role", methods=["POST"])
@admin_required(super_only=True)
def user_role(uid):
    """Change le rôle : client, gestionnaire ou super-administrateur. Sans champ `role`, bascule client <-> gestionnaire."""
    db = get_db()
    row = db.execute("SELECT email, is_admin, admin_role FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        abort(404)
    role = request.form.get("role") or ("client" if row["is_admin"] else "manager")
    if uid == current_user()["id"]:
        flash("Vous ne pouvez pas modifier votre propre rôle.", "error")
    elif role not in ROLE_LABELS:
        flash("Rôle inconnu.", "error")
    else:
        db.execute("UPDATE users SET is_admin = ?, admin_role = ? WHERE id = ?", (0 if role == "client" else 1, None if role == "client" else role, uid))
        db.commit()
        log_action("utilisateur %s : rôle %s", row["email"], ROLE_LABELS[role])
        flash("Rôle mis à jour.", "ok")
    return redirect(url_for("admin.users"))


@bp.route("/messages", methods=["GET", "POST"])
@admin_required
def messages():
    db = get_db()
    if request.method == "POST":
        mid, reply = request.form.get("id", type=int), request.form.get("reply", "").strip()[:2000]
        if reply:
            db.execute("UPDATE contact_messages SET reply = ?, replied_at = ?, handled = 1 WHERE id = ?", (reply, utc_now(), mid))
            log_action("réponse au message %s enregistrée", mid)
            flash("Réponse enregistrée. Envoyez-la au client avec le bouton « Répondre par e-mail ».", "ok")
        else:
            db.execute("UPDATE contact_messages SET handled = 1 WHERE id = ?", (mid,))
        db.commit()
        return redirect(url_for("admin.messages"))
    return render_template("admin/messages.html", rows=db.execute("SELECT * FROM contact_messages ORDER BY handled, id DESC").fetchall())


@bp.route("/audit")
@admin_required(super_only=True)
def audit_page():
    """Journal filtrable par administrateur, date et mot clé ; ?export=csv."""
    db, who, start, end, q = get_db(), request.args.get("who", ""), request.args.get("from", ""), request.args.get("to", ""), request.args.get("q", "").strip()[:60]
    where, params = [], []
    if who:
        where.append("admin_email = ?"); params.append(who)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", start):
        where.append("date(created_at) >= ?"); params.append(start)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", end):
        where.append("date(created_at) <= ?"); params.append(end)
    if q:
        where.append("action LIKE ?"); params.append("%" + q.replace("%", "") + "%")
    sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT 500"
    rows = db.execute(sql, params).fetchall()
    if request.args.get("export") == "csv":
        from blueprints.admin_extra import csv_response
        return csv_response("journal.csv", ["date", "administrateur", "action"], [(r["created_at"], r["admin_email"], r["action"]) for r in rows])
    admins = [r[0] for r in db.execute("SELECT DISTINCT admin_email FROM audit_log ORDER BY 1")]
    return render_template("admin/audit.html", rows=rows, admins=admins, who=who, start=start, end=end, q=q)


@bp.route("/image-search")
@admin_required
def image_search():
    """Page « Recherche par image » : rendue côté serveur avec les données initiales, puis actualisée par /admin/api/image-search.
    Période et comparaison viennent de l'URL (?range=30&compare=prev) ; une valeur invalide revient au défaut."""
    from blueprints.admin_api import image_search_payload
    days = request.args.get("range", "30")
    days = int(days) if days in [str(r) for r in analytics.SEARCH_RANGES] else 30
    compare = request.args.get("compare", "none")
    compare = compare if compare in analytics.COMPARE_MODES else "none"
    return render_template("admin/image_search.html", data=image_search_payload(get_db(), days, compare), days=days, compare=compare)


@bp.route("/feedback")
@admin_required
def feedback():
    """Retours « pertinent / pas pertinent » par produit ; ?format=csv exporte les votes bruts (pour enrichir l'évaluation)."""
    db = get_db()
    if request.args.get("format") == "csv":
        import csv
        import io
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["date", "product_id", "vote", "query_hash"])
        w.writerows(db.execute("SELECT created_at, product_id, vote, query_hash FROM search_feedback ORDER BY id").fetchall())
        from flask import Response
        return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=search_feedback.csv"})
    rows = db.execute("""SELECT p.id, p.name, SUM(f.vote = 1) AS up, SUM(f.vote = -1) AS down FROM search_feedback f
                         JOIN products p ON p.id = f.product_id GROUP BY p.id ORDER BY down DESC, up DESC LIMIT 100""").fetchall()
    return render_template("admin/feedback.html", rows=rows)


# ============================================================================ codes promo
@bp.route("/promos", methods=["GET", "POST"])
@admin_required(super_only=True)
def promos():
    db = get_db()
    errors, values = [], {"code": "", "percent": "", "expires_at": "", "min_amount": "", "max_uses": ""}
    if request.method == "POST":
        values = {k: request.form.get(k, "").strip() for k in values}
        values["code"] = values["code"].upper()
        if values["expires_at"] and not re.match(r"^\d{4}-\d{2}-\d{2}$", values["expires_at"]):
            errors.append("Date d'expiration invalide.")
        if values["min_amount"] and not values["min_amount"].isdigit():
            errors.append("Le montant minimum doit être un nombre entier de MAD.")
        if values["max_uses"] and not (values["max_uses"].isdigit() and int(values["max_uses"]) >= 1):
            errors.append("La limite d'utilisations doit être un entier supérieur à 0.")
        if not CODE.match(values["code"]):
            errors.append("Le code doit faire 3 à 20 caractères : lettres sans accent et chiffres.")
        if not (values["percent"].isdigit() and 1 <= int(values["percent"]) <= 90):
            errors.append("La réduction doit être un nombre entier entre 1 et 90 %.")
        if not errors and db.execute("SELECT 1 FROM promo_codes WHERE code = ?", (values["code"],)).fetchone():
            errors.append("Ce code existe déjà.")
        if not errors:
            db.execute("INSERT INTO promo_codes (code, percent, expires_at, min_amount, max_uses) VALUES (?,?,?,?,?)",
                       (values["code"], int(values["percent"]), values["expires_at"] or None, int(values["min_amount"] or 0),
                        int(values["max_uses"]) if values["max_uses"] else None))
            db.commit()
            log_action("code promo %s (-%s %%) créé", values["code"], values["percent"])
            flash("Code %s créé (−%s %%)." % (values["code"], values["percent"]), "ok")
            return redirect(url_for("admin.promos"))
    rows = db.execute("""SELECT c.*, (SELECT COUNT(*) FROM orders o WHERE o.promo_code = c.code AND o.status != 'Annulée') AS uses
                         FROM promo_codes c ORDER BY c.active DESC, c.code""").fetchall()
    return render_template("admin/promos.html", promos=rows, errors=errors, values=values, today=utc_now()[:10]), (400 if errors else 200)


def get_promo(code):
    row = get_db().execute("SELECT * FROM promo_codes WHERE code = ?", (code,)).fetchone()
    if not row:
        abort(404)
    return row


@bp.route("/promos/<code>/toggle", methods=["POST"])
@admin_required(super_only=True)
def promo_toggle(code):
    promo = get_promo(code)
    db = get_db()
    db.execute("UPDATE promo_codes SET active = ? WHERE code = ?", (0 if promo["active"] else 1, code))
    db.commit()
    log_action("code promo %s %s", code, "désactivé" if promo["active"] else "activé")
    flash("Code %s %s." % (code, "désactivé" if promo["active"] else "activé"), "ok")
    return redirect(url_for("admin.promos"))


@bp.route("/promos/<code>/delete", methods=["POST"])
@admin_required(super_only=True)
def promo_delete(code):
    get_promo(code)
    db = get_db()
    if db.execute("SELECT 1 FROM orders WHERE promo_code = ?", (code,)).fetchone():
        flash("Le code %s a déjà été utilisé : désactivez-le plutôt que de le supprimer." % code, "error")
    else:
        db.execute("DELETE FROM promo_codes WHERE code = ?", (code,))
        db.commit()
        log_action("code promo %s supprimé", code)
        flash("Code %s supprimé." % code, "ok")
    return redirect(url_for("admin.promos"))


from blueprints import admin_extra      # noqa: E402,F401  (pages supplémentaires : analytique, stock, clients, avis, réglages, moteur CBIR…)
from blueprints import admin_api        # noqa: E402,F401  (API JSON : badges du menu, recherche globale)
