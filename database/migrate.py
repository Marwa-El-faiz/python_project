"""Migrations idempotentes de la base SQLite de Vistora (on peut les relancer sans risque).

Usage (depuis la racine du projet) :
    python database/migrate.py                    # migre database/products.db
    python database/migrate.py chemin/autre.db    # migre une autre base
    python database/migrate.py --keep-latest      # A5 : en cas d'avis en double, garde le plus récent de chacun

Aucune donnée n'est supprimée sans l'option explicite --keep-latest. Une copie de sauvegarde
(<base>.bak) est créée avant la première modification.
"""
import os
import shutil
import sqlite3
import sys

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "products.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # permet « from database.init_db import … » en lançant le script


def has_index(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (name,)).fetchone() is not None


def duplicate_reviews(conn):
    return conn.execute("""SELECT user_id, product_id, COUNT(*) FROM reviews
                           GROUP BY user_id, product_id HAVING COUNT(*) > 1""").fetchall()


def step_a5_unique_reviews(conn, keep_latest=False):
    """A5 : un seul avis par (utilisateur, produit)."""
    if has_index(conn, "ux_reviews_user_product"):
        return False
    dups = duplicate_reviews(conn)
    if dups and not keep_latest:
        lignes = ", ".join("utilisateur %d / produit %d (%d avis)" % d for d in dups)
        raise SystemExit("Migration A5 interrompue : avis en double (%s).\n"
                         "Relancez avec --keep-latest pour ne garder que le plus récent de chacun." % lignes)
    if dups:
        conn.execute("""DELETE FROM reviews WHERE id NOT IN
                        (SELECT MAX(id) FROM reviews GROUP BY user_id, product_id)""")
    conn.execute("CREATE UNIQUE INDEX ux_reviews_user_product ON reviews (user_id, product_id)")
    return True


INDEXES_A12 = [("idx_products_category", "products", "category"), ("idx_reviews_product", "reviews", "product_id"),
               ("idx_favorites_user", "favorites", "user_id"), ("idx_cart_items_user", "cart_items", "user_id"),
               ("idx_orders_user", "orders", "user_id")]


def step_a12_indexes(conn):
    """A12 : index sur les colonnes utilisées par les filtres et les jointures."""
    created = False
    for name, table, column in INDEXES_A12:
        if not has_index(conn, name):
            conn.execute("CREATE INDEX %s ON %s (%s)" % (name, table, column))
            created = True
    return created


def columns(conn, table):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)}


def step_b10_flash_sales(conn):
    """B10 : fin réelle de la vente flash (flash_end) et stock de départ (flash_stock) pour calculer le % vendu.
    Les produits qui avaient un « % vendus » figé reçoivent un stock de départ cohérent avec leur stock actuel
    et une fin d'offre dans 7 jours (offre de démonstration)."""
    if "flash_end" in columns(conn, "products"):
        return False
    conn.execute("ALTER TABLE products ADD COLUMN flash_end TEXT")
    conn.execute("ALTER TABLE products ADD COLUMN flash_stock INTEGER NOT NULL DEFAULT 0")
    conn.execute("""UPDATE products
                    SET flash_stock = CAST(ROUND(stock * 100.0 / (100 - sold_percent)) AS INTEGER),
                        flash_end = datetime('now', '+7 days')
                    WHERE old_price IS NOT NULL AND sold_percent > 0 AND sold_percent < 100""")
    return True


def step_b4_order_columns(conn):
    """B4 : mode de livraison et code promo mémorisés dans la commande."""
    cols, changed = columns(conn, "orders"), False
    if "delivery" not in cols:
        conn.execute("ALTER TABLE orders ADD COLUMN delivery TEXT NOT NULL DEFAULT 'standard'")
        changed = True
    if "promo_code" not in cols:
        conn.execute("ALTER TABLE orders ADD COLUMN promo_code TEXT")
        changed = True
    return changed


def step_v2_products_columns(conn):
    """v2 : sous-catégorie et couleur dominante des produits."""
    cols, changed = columns(conn, "products"), False
    for name in ("subcategory", "color"):
        if name not in cols:
            conn.execute("ALTER TABLE products ADD COLUMN %s TEXT" % name)
            changed = True
    return changed


def step_v2_orders_columns(conn):
    """v2 : paiement à la livraison, acceptation des conditions, dates de livraison / annulation / retour."""
    cols, changed = columns(conn, "orders"), False
    for name, ddl in (("payment_method", "TEXT NOT NULL DEFAULT 'card'"), ("terms_accepted_at", "TEXT"), ("delivered_at", "TEXT"),
                      ("cancelled_at", "TEXT"), ("return_requested_at", "TEXT"), ("return_reason", "TEXT"),
                      ("return_refused_at", "TEXT")):
        if name not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN %s %s" % (name, ddl))
            changed = True
    if "delivered_at" not in cols and {"created_at", "status"} <= cols:   # commandes déjà livrées : date inconnue, on prend celle de la commande
        conn.execute("UPDATE orders SET delivered_at = created_at WHERE status = 'Livrée' AND delivered_at IS NULL")
    return changed


def step_v2_tables(conn):
    """v2 : nouvelles tables (mots de passe oubliés, adresses, retours utilisateurs, alertes, journal, contact…)."""
    from database.init_db import SCHEMA_V2
    before = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table','index')").fetchone()[0]
    conn.executescript(SCHEMA_V2)
    return conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table','index')").fetchone()[0] != before


def step_v3_admin_columns(conn):
    """v3 : rôles et comptes désactivables, produits archivables, codes promo avancés, notes de commande, réponses aux messages."""
    changed = False
    for table, name, ddl in (("users", "admin_role", "TEXT"), ("users", "is_active", "INTEGER NOT NULL DEFAULT 1"),
                             ("users", "last_login", "TEXT"), ("products", "active", "INTEGER NOT NULL DEFAULT 1"),
                             ("orders", "admin_note", "TEXT"), ("orders", "cancel_reason", "TEXT"),
                             ("promo_codes", "expires_at", "TEXT"), ("promo_codes", "min_amount", "REAL NOT NULL DEFAULT 0"),
                             ("promo_codes", "max_uses", "INTEGER")):
        cols = columns(conn, table)
        if cols and name not in cols:                       # table absente (base minimale) : rien à faire
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))
            changed = True
    if columns(conn, "contact_messages") and "reply" not in columns(conn, "contact_messages"):          # la table est créée par SCHEMA_V2 (étape suivante) sans ces colonnes si elle est ancienne
        conn.execute("ALTER TABLE contact_messages ADD COLUMN reply TEXT")
        conn.execute("ALTER TABLE contact_messages ADD COLUMN replied_at TEXT")
        changed = True
    if columns(conn, "order_history") and {"status", "created_at"} <= columns(conn, "orders"):   # commandes d'avant la v3 : une ligne d'historique avec leur statut actuel
        n = conn.execute("""INSERT INTO order_history (order_id, status, by_who, note, created_at)
                            SELECT id, status, 'migration', 'Historique reconstitué (commande antérieure à la v3)', created_at FROM orders
                            WHERE id NOT IN (SELECT order_id FROM order_history)""").rowcount
        changed = changed or n > 0
    return changed


def step_v4_cbir_columns(conn):
    """v4 : mesures de la recherche par image (durée, score, moteur…) et rang/score des votes + index sur la date."""
    changed = False
    for table, name, ddl in (("visual_searches", "duration_ms", "INTEGER"), ("visual_searches", "top_score", "REAL"),
                             ("visual_searches", "result_count", "INTEGER"), ("visual_searches", "top_category", "TEXT"),
                             ("visual_searches", "engine", "TEXT"), ("visual_searches", "threshold_mode", "TEXT"),
                             ("visual_searches", "source", "TEXT"), ("search_feedback", "rank", "INTEGER"),
                             ("search_feedback", "score", "REAL")):
        cols = columns(conn, table)
        if cols and name not in cols:                       # table absente (base minimale) : rien à faire
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))
            changed = True
    if columns(conn, "visual_searches") and not has_index(conn, "idx_visual_created"):
        conn.execute("CREATE INDEX idx_visual_created ON visual_searches (created_at)")
        changed = True
    return changed


def step_v4_visual_user_nullable(conn):
    """v4 : visual_searches.user_id devient facultatif (recherches des visiteurs anonymes).
    SQLite ne sait pas retirer un NOT NULL : on reconstruit la table en copiant les lignes (aucune n'est perdue)."""
    info = {r[1]: r for r in conn.execute("PRAGMA table_info(visual_searches)")}
    if not info or not info["user_id"][3] or "duration_ms" not in info:   # absente, déjà facultatif, ou colonnes v4 pas encore ajoutées
        return False
    cols = "id, user_id, q, ranked, created_at, duration_ms, top_score, result_count, top_category, engine, threshold_mode, source"
    conn.executescript("""
        DROP TABLE IF EXISTS visual_searches_new;
        CREATE TABLE visual_searches_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            q TEXT NOT NULL DEFAULT '',
            ranked TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            duration_ms INTEGER, top_score REAL, result_count INTEGER, top_category TEXT,
            engine TEXT, threshold_mode TEXT, source TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE);
        INSERT INTO visual_searches_new (%s) SELECT %s FROM visual_searches;
        DROP TABLE visual_searches;
        ALTER TABLE visual_searches_new RENAME TO visual_searches;
        CREATE INDEX IF NOT EXISTS idx_visual_user ON visual_searches (user_id);
        CREATE INDEX IF NOT EXISTS idx_visual_created ON visual_searches (created_at);
    """ % (cols, cols))
    return True


STEPS = [("A5 : avis uniques par utilisateur et produit", step_a5_unique_reviews),
         ("A12 : index de performance", step_a12_indexes),
         ("B10 : ventes flash avec fin réelle et stock de départ", step_b10_flash_sales),
         ("B4 : mode de livraison et code promo dans les commandes", step_b4_order_columns),
         ("v2 : sous-catégorie et couleur des produits", step_v2_products_columns),
         ("v2 : paiement, livraison, annulation et retours dans les commandes", step_v2_orders_columns),
         ("v2/v3 : nouvelles tables (dont réglages, historiques)", step_v2_tables),
         ("v3 : administration (rôles, archivage, promos avancées, notes, réponses)", step_v3_admin_columns),
         ("v4 : mesures de la recherche par image", step_v4_cbir_columns),
         ("v4 : recherches par image des visiteurs anonymes (user_id facultatif)", step_v4_visual_user_nullable)]


def migrate(db_path=DB_PATH, keep_latest=False):
    """Applique les migrations manquantes ; retourne la liste des étapes réellement appliquées."""
    if not os.path.exists(db_path + ".bak"):
        shutil.copyfile(db_path, db_path + ".bak")
    conn = sqlite3.connect(db_path)
    applied = []
    try:
        for label, step in STEPS:
            kwargs = {"keep_latest": keep_latest} if step is step_a5_unique_reviews else {}
            if step(conn, **kwargs):
                applied.append(label)
        conn.commit()
    finally:
        conn.close()
    return applied


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    done = migrate(args[0] if args else DB_PATH, keep_latest="--keep-latest" in sys.argv)
    print("\n".join("Appliqué : " + d for d in done) if done else "Base déjà à jour : rien à faire.")
