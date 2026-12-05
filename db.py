"""Connexion SQLite (une par requête) et requêtes sur les produits."""
import sqlite3

from flask import current_app, g

# B10 : % vendu d'une vente flash, calculé à partir du stock de départ et du stock restant
SOLD_PCT = ("CASE WHEN p.flash_stock > 0 THEN CAST(ROUND(MAX(0, MIN(p.flash_stock, p.flash_stock - p.stock)) * 100.0"
            " / p.flash_stock) AS INTEGER) ELSE 0 END")
FLASH_ACTIVE = "(p.old_price IS NOT NULL AND p.flash_end IS NOT NULL AND p.flash_end > datetime('now'))"

SELECT_PRODUCTS = """
    SELECT p.*, ROUND(AVG(r.rating), 1) AS avg_rating, COUNT(r.id) AS n_reviews, """ + SOLD_PCT + """ AS sold_pct
    FROM products p LEFT JOIN reviews r ON r.product_id = p.id
"""
ORDERS = {"id": "p.id", "new": "p.id DESC", "price_asc": "p.price ASC", "random": "RANDOM()",
          "discount": "sold_pct DESC, p.id"}


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DB_PATH"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)


def visible(where, archived=False):
    """v3 : la vitrine ne montre jamais les produits archivés (active = 0) ; l'administration les demande avec archived=True."""
    if archived:
        return where
    return "p.active = 1" + (" AND (" + where + ")" if where else "")


def query_products(where="", params=(), order="id", limit=None, offset=0, archived=False):
    """Liste de produits avec note moyenne. `order` vient de la table ORDERS (jamais de l'utilisateur)."""
    where = visible(where, archived)
    sql = SELECT_PRODUCTS + (" WHERE " + where if where else "") + " GROUP BY p.id ORDER BY " + ORDERS[order]
    if limit:
        sql += " LIMIT %d OFFSET %d" % (int(limit), int(offset))
    return get_db().execute(sql, params).fetchall()


def count_products(where="", params=(), archived=False):
    where = visible(where, archived)
    sql = "SELECT COUNT(*) FROM products p" + (" WHERE " + where if where else "")
    return get_db().execute(sql, params).fetchone()[0]


def paginate(where, params, order, page, per_page, archived=False):
    """A14 : une page de produits. Retourne (produits, page corrigée, nombre de pages, total)."""
    total = count_products(where, params, archived)
    pages = max(1, -(-total // per_page))
    page = min(max(1, page), pages)
    return query_products(where, params, order, limit=per_page, offset=(page - 1) * per_page, archived=archived), page, pages, total


def discount_pct(p):
    if p["old_price"] and p["old_price"] > p["price"]:
        return round((1 - p["price"] / p["old_price"]) * 100)
    return 0


def audit(db, who, action):
    """Journal d'activité de l'administration (table audit_log) ; la validation est faite par l'appelant."""
    db.execute("INSERT INTO audit_log (admin_email, action) VALUES (?, ?)", (who, action[:300]))
