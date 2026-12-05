"""Crée la base SQLite de Vistora (21 tables : 9 de base + 9 ajoutées en v2 + 3 en v3).

Usage (depuis la racine du projet) :
    python database/init_db.py           # crée les tables si elles n'existent pas
    python database/init_db.py --reset   # supprime puis recrée la base (efface tout)
"""
import os
import sqlite3
import sys

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "products.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    category     TEXT NOT NULL,
    price        REAL NOT NULL,
    old_price    REAL,                 -- prix barré (promo), facultatif
    image_path   TEXT NOT NULL,        -- ex : dataset/maison/lampe.jpg
    brand        TEXT,
    description  TEXT,
    stock        INTEGER NOT NULL DEFAULT 0,
    badge        TEXT,                 -- ex : Nouveau, Best-seller
    sold_percent INTEGER NOT NULL DEFAULT 0,   -- ancien champ figé, plus utilisé pour l'affichage (voir flash_stock)
    flash_end    TEXT,                 -- B10 : fin de la vente flash (UTC, 'AAAA-MM-JJ HH:MM:SS') ; NULL = pas de vente flash
    flash_stock  INTEGER NOT NULL DEFAULT 0,   -- B10 : stock au début de l'offre ; % vendus = (flash_stock - stock) / flash_stock
    subcategory  TEXT,                 -- v2 : sous-catégorie (ex. Robes, Chaussures) ; NULL = aucune
    color        TEXT,                 -- v2 : couleur dominante de la photo (calculée, ex. Bleu)
    active       INTEGER NOT NULL DEFAULT 1,   -- v3 : 0 = archivé (retiré de la vitrine, conservé en base)
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    admin_role    TEXT,                                 -- v3 : 'super' ou 'manager' (NULL + is_admin = super)
    is_active     INTEGER NOT NULL DEFAULT 1,           -- v3 : 0 = compte désactivé (connexion refusée)
    last_login    TEXT                                  -- v3
);

CREATE TABLE IF NOT EXISTS cart_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity   INTEGER NOT NULL DEFAULT 1,
    UNIQUE (user_id, product_id),
    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS orders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    total      REAL NOT NULL,
    shipping   REAL NOT NULL DEFAULT 0,
    discount   REAL NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'Confirmée',   -- Confirmée → Préparée → Expédiée → Livrée
    delivery   TEXT NOT NULL DEFAULT 'standard',    -- B4 : 'standard' ou 'express'
    promo_code TEXT,                                -- B4 : code promo utilisé, s'il y en a un
    full_name  TEXT,
    address    TEXT,
    city       TEXT,
    phone      TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    payment_method      TEXT NOT NULL DEFAULT 'card',   -- v2 : 'card' (fictive) ou 'cod' (paiement à la livraison simulé)
    terms_accepted_at   TEXT,                           -- v2 : acceptation des conditions de vente
    delivered_at        TEXT,                           -- v2 : date de livraison (départ du délai de retour)
    cancelled_at        TEXT,                           -- v2
    return_requested_at TEXT,                           -- v2
    return_reason       TEXT,                           -- v2
    return_refused_at   TEXT,                           -- v2
    admin_note          TEXT,                           -- v3 : note interne (jamais montrée au client)
    cancel_reason       TEXT,                           -- v3
    FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS order_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity   INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    FOREIGN KEY (order_id)   REFERENCES orders(id)   ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id)
);

CREATE TABLE IF NOT EXISTS favorites (
    user_id    INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, product_id),
    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reviews (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    rating     INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    title      TEXT,
    comment    TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

-- A5 : un seul avis par utilisateur et par produit (le même index est ajouté aux bases existantes par migrate.py)
CREATE UNIQUE INDEX IF NOT EXISTS ux_reviews_user_product ON reviews (user_id, product_id);

-- A12 : index sur les colonnes filtrées (le même jeu est ajouté aux bases existantes par migrate.py)
CREATE INDEX IF NOT EXISTS idx_products_category ON products (category);
CREATE INDEX IF NOT EXISTS idx_reviews_product   ON reviews (product_id);
CREATE INDEX IF NOT EXISTS idx_favorites_user    ON favorites (user_id);
CREATE INDEX IF NOT EXISTS idx_cart_items_user   ON cart_items (user_id);
CREATE INDEX IF NOT EXISTS idx_orders_user       ON orders (user_id);

CREATE TABLE IF NOT EXISTS promo_codes (
    code    TEXT PRIMARY KEY,
    percent INTEGER NOT NULL CHECK (percent BETWEEN 1 AND 90),
    active  INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT,                                    -- v3 : date de fin (incluse), facultative
    min_amount REAL NOT NULL DEFAULT 0,                 -- v3 : montant minimum du panier
    max_uses   INTEGER                                  -- v3 : nombre maximal d'utilisations (NULL = illimité)
);
"""

# v2 : tables ajoutées pour les nouvelles fonctionnalités. Même DDL pour les bases neuves et pour migrate.py (idempotent).
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS password_resets (          -- mot de passe oublié : on ne stocke que l'empreinte du jeton
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    used_at    TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS addresses (                -- carnet d'adresses
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    label      TEXT NOT NULL DEFAULT 'Domicile',
    full_name  TEXT NOT NULL,
    address    TEXT NOT NULL,
    city       TEXT NOT NULL,
    phone      TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS search_feedback (          -- « pertinent / pas pertinent » sur les résultats de la recherche par image
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    voter      TEXT NOT NULL,                         -- 'u<id>' (connecté) ou 'a<jeton>' (anonyme)
    product_id INTEGER NOT NULL,
    vote       INTEGER NOT NULL CHECK (vote IN (-1, 1)),
    query_hash TEXT NOT NULL,                         -- empreinte de la recherche (jamais la photo)
    rank       INTEGER,                               -- v4 : position du résultat voté (1 = premier) ; NULL pour les anciens votes
    score      REAL,                                  -- v4 : score de similarité du résultat voté
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (voter, product_id, query_hash),
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS review_votes (             -- avis « utile »
    review_id INTEGER NOT NULL,
    user_id   INTEGER NOT NULL,
    PRIMARY KEY (review_id, user_id),
    FOREIGN KEY (review_id) REFERENCES reviews(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id)   REFERENCES users(id)   ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stock_alerts (             -- « prévenez-moi du retour en stock »
    user_id     INTEGER NOT NULL,
    product_id  INTEGER NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    notified_at TEXT,
    PRIMARY KEY (user_id, product_id),
    FOREIGN KEY (user_id)    REFERENCES users(id)    ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_log (                -- journal d'activité de l'administration
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_email TEXT NOT NULL,
    action      TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS contact_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    email      TEXT NOT NULL,
    subject    TEXT NOT NULL,
    message    TEXT NOT NULL,
    handled    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    reply      TEXT,                                    -- v3 : réponse rédigée par l'administration
    replied_at TEXT
);

CREATE TABLE IF NOT EXISTS visual_searches (          -- historique + journal des recherches photo : résultats seulement, jamais la photo
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,                               -- v4 : NULL = visiteur anonyme (ou ancienne recherche anonymisée)
    q          TEXT NOT NULL DEFAULT '',
    ranked     TEXT NOT NULL,                         -- JSON [[product_id, score], ...]
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    duration_ms    INTEGER,                           -- v4 : durée de la recherche (NULL pour les anciennes lignes)
    top_score      REAL,                              -- v4 : score du 1er résultat
    result_count   INTEGER,                           -- v4 : nombre de résultats renvoyés
    top_category   TEXT,                              -- v4 : catégorie du 1er résultat
    engine         TEXT,                              -- v4 : moteur utilisé (baseline, cbir…)
    threshold_mode TEXT,                              -- v4 : mode de seuil appliqué
    source         TEXT,                              -- v4 : upload / camera / crop
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (                 -- v3 : réglages de la boutique modifiables dans l'administration
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_history (            -- v3 : historique des changements de statut
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL,
    status     TEXT NOT NULL,
    by_who     TEXT NOT NULL DEFAULT 'client',
    note       TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stock_movements (          -- v3 : historique des mouvements de stock
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    delta      INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    by_who     TEXT NOT NULL DEFAULT 'système',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_history_order  ON order_history (order_id);
CREATE INDEX IF NOT EXISTS idx_movements_prod ON stock_movements (product_id);
CREATE INDEX IF NOT EXISTS idx_products_subcategory ON products (category, subcategory);
CREATE INDEX IF NOT EXISTS idx_addresses_user       ON addresses (user_id);
CREATE INDEX IF NOT EXISTS idx_visual_user          ON visual_searches (user_id);
"""


def init_db(reset=False):
    if reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_V2)
    conn.commit()
    conn.close()
    print("Base de données prête :", DB_PATH)


if __name__ == "__main__":
    init_db(reset="--reset" in sys.argv)
