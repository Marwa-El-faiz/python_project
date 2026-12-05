"""Données de démonstration : génération reproductible, idempotente, strictement séparée des vraies données."""
import sqlite3

import pytest

from tools import seed_demo_analytics as seed


def compteurs(path):
    c = sqlite3.connect(path)
    try:
        return {t: c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for t in
                ("users", "orders", "order_items", "order_history", "visual_searches", "search_feedback", "stock_movements",
                 "audit_log", "contact_messages", "reviews")}
    finally:
        c.close()


@pytest.fixture
def base(db_path):
    return db_path


def lancer(base, *args):
    return seed.main([base, "--orders", "120", "--searches", "200", *args])


def test_genere_puis_idempotent(base):
    avant = compteurs(base)
    assert lancer(base) == 0
    apres = compteurs(base)
    assert apres["orders"] > avant["orders"] and apres["visual_searches"] > avant["visual_searches"]
    assert apres["audit_log"] == avant["audit_log"] + 200
    lancer(base)                                                    # 2e lancement : rien de plus
    assert compteurs(base) == apres


def test_reproductible_avec_la_meme_graine(base, tmp_path):
    import shutil
    autre = str(tmp_path / "autre.db")
    shutil.copyfile(base, autre)
    lancer(base)
    lancer(autre)
    assert compteurs(base) == compteurs(autre)


def test_remove_demo_ne_touche_pas_aux_vraies_donnees(base):
    avant = compteurs(base)
    lancer(base)
    assert seed.main([base, "--remove-demo"]) == 0
    assert compteurs(base) == avant


def test_reset_demo_regenere(base):
    lancer(base)
    premier = compteurs(base)
    lancer(base, "--reset-demo")
    assert compteurs(base) == premier


def test_donnees_coherentes(base):
    lancer(base)
    c = sqlite3.connect(base)
    # chaque commande de démo a des lignes, un historique, et un total = sous-total - remise + livraison
    for oid, total, shipping, discount in c.execute("SELECT id, total, shipping, discount FROM orders WHERE admin_note = '[demo]'"):
        sub = c.execute("SELECT SUM(quantity * unit_price) FROM order_items WHERE order_id = ?", (oid,)).fetchone()[0]
        assert sub is not None and abs(total - (sub - discount + shipping)) < 0.01
        assert c.execute("SELECT COUNT(*) FROM order_history WHERE order_id = ?", (oid,)).fetchone()[0] >= 1
    # aucune date dans le futur ; chaque vote de démo porte un rang et un score
    assert c.execute("SELECT COUNT(*) FROM orders WHERE created_at > datetime('now')").fetchone()[0] == 0
    n_ko = c.execute("SELECT COUNT(*) FROM search_feedback WHERE voter LIKE 'ademo%' AND (rank IS NULL OR rank < 1 OR score IS NULL)").fetchone()[0]
    assert n_ko == 0
    c.close()


def test_comptes_de_demo_ne_peuvent_pas_se_connecter(base):
    lancer(base)
    c = sqlite3.connect(base)
    assert c.execute("SELECT COUNT(*) FROM users WHERE email LIKE '%@demo.vistora.ma' AND password_hash != '!'").fetchone()[0] == 0
