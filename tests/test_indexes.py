"""A12 : index présents (base neuve ET base migrée) et réellement utilisés par SQLite."""
import os
import sqlite3
import sys

import pytest
from conftest import ROOT

sys.path.insert(0, os.path.join(ROOT, "database"))
import migrate  # noqa: E402

REQUETES = {  # index attendu -> requête de l'application qui doit l'utiliser
    "idx_products_category": "SELECT * FROM products WHERE category = 'Maison'",
    "idx_reviews_product": "SELECT * FROM reviews WHERE product_id = 1",
    "idx_favorites_user": "SELECT product_id FROM favorites WHERE user_id = 1",
    "idx_cart_items_user": "SELECT * FROM cart_items WHERE user_id = 1",
    "idx_orders_user": "SELECT * FROM orders WHERE user_id = 1",
}


def noms_index(path):
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()


def test_A12_index_sur_base_neuve(db_path):
    assert set(REQUETES) <= noms_index(db_path)


def test_A12_migration_ajoute_les_index_puis_est_idempotente(db_path):
    conn = sqlite3.connect(db_path)
    for name in REQUETES:
        conn.execute("DROP INDEX " + name)
    conn.commit()
    conn.close()
    assert set(REQUETES).isdisjoint(noms_index(db_path))
    assert any("A12" in step for step in migrate.migrate(db_path))
    assert set(REQUETES) <= noms_index(db_path)
    assert migrate.migrate(db_path) == []


@pytest.mark.parametrize("index,sql", REQUETES.items())
def test_A12_les_requetes_font_une_recherche_indexee_pas_un_balayage(db_path, index, sql):
    conn = sqlite3.connect(db_path)
    plan = " ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql))
    conn.close()
    # favorites : SQLite préfère l'index automatique de sa clé primaire (user_id, product_id), déjà équivalent
    assert plan.startswith("SEARCH") and "INDEX" in plan, plan
