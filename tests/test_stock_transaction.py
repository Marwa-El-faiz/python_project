"""A11 : le stock est décrémenté dans UNE transaction ; un article indisponible annule toute la commande."""
import sqlite3
import threading

from werkzeug.security import generate_password_hash

import checkout
from conftest import ajax, csrf, rows
from test_checkout import ADDRESS, commande_complete, fill_cart

INFO = dict(full_name="A B", address="1 rue test", city="Rabat", phone="0600000000")


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def test_article_epuise_entre_temps_annule_tout_et_informe(logged, db_path):
    fill_cart(logged, 2, 1)                                                    # Théière, stock 14
    fill_cart(logged, 1, 2)                                                    # Babouches, stock 3
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 1 WHERE id = 1")                 # quelqu'un d'autre en prend 2
    conn.commit()
    conn.close()
    r = commande_complete(logged)
    assert r.status_code == 302 and "/cart" in r.headers["Location"]
    assert rows(db_path, "SELECT COUNT(*) FROM orders") == [(0,)]              # aucune commande
    assert rows(db_path, "SELECT stock FROM products WHERE id IN (1,2) ORDER BY id") == [(1,), (14,)]   # rien n'a été débité (même la théière)
    assert rows(db_path, "SELECT product_id, quantity FROM cart_items ORDER BY product_id") == [(1, 1), (2, 1)]   # panier ajusté


def test_message_clair_quand_l_article_n_est_plus_disponible(logged, db_path):
    fill_cart(logged, 1, 2)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 0 WHERE id = 1")
    conn.commit()
    conn.close()
    commande_complete(logged)
    assert rows(db_path, "SELECT * FROM cart_items") == []                    # article épuisé : retiré du panier and rows(db_path, "SELECT COUNT(*) FROM orders") == [(0,)]


def test_message_flash_apres_echec(logged, db_path):
    fill_cart(logged, 1, 2)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 1 WHERE id = 1")
    conn.commit()
    conn.close()
    from test_checkout import step
    step(logged, "/checkout/address", **ADDRESS)
    step(logged, "/checkout/delivery", delivery="standard")
    r = step(logged, "/checkout/payment", accept_terms="1")
    html = logged.get(r.headers["Location"]).get_data(as_text=True)
    assert "Babouches en cuir" in html and "reste 1" in html and "aucune commande" in html


def test_dernier_exemplaire_deux_acheteurs_simultanes(db_path):
    """Deux connexions SQLite distinctes commandent en même temps la dernière unité : une seule réussit."""
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 1 WHERE id = 2")
    conn.execute("INSERT INTO users (id, name, email, password_hash) VALUES (2,'Salma','salma@email.ma',?)", (generate_password_hash("x12345"),))
    conn.executemany("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?,2,1)", [(1,), (2,)])
    conn.commit()
    conn.close()

    results, barrier = {}, threading.Barrier(2)

    def buyer(uid):
        c = connect(db_path)
        barrier.wait()
        results[uid] = checkout.place_order(c, uid, INFO)
        c.close()

    threads = [threading.Thread(target=buyer, args=(u,)) for u in (1, 2)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    winners = [u for u, (oid, problems) in results.items() if oid]
    losers = [u for u, (oid, problems) in results.items() if not oid]
    assert len(winners) == 1 and len(losers) == 1
    assert results[losers[0]][1][0]["available"] == 0
    assert rows(db_path, "SELECT stock FROM products WHERE id = 2") == [(0,)]            # jamais négatif
    assert rows(db_path, "SELECT COUNT(*), SUM(quantity) FROM orders o JOIN order_items i ON i.order_id = o.id") == [(1, 1)]


def test_le_stock_ne_devient_jamais_negatif_sous_charge(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 3 WHERE id = 2")
    for uid in range(2, 9):
        conn.execute("INSERT INTO users (id, name, email, password_hash) VALUES (?,?,?,'x')", (uid, "U%d" % uid, "u%d@e.ma" % uid))
    for uid in range(1, 9):
        conn.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?,2,1)", (uid,))
    conn.commit()
    conn.close()
    results, barrier = [], threading.Barrier(8)

    def buyer(uid):
        c = connect(db_path)
        barrier.wait()
        results.append(checkout.place_order(c, uid, INFO)[0])
        c.close()

    threads = [threading.Thread(target=buyer, args=(u,)) for u in range(1, 9)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for r in results if r) == 3                                  # 3 unités → exactement 3 commandes
    assert rows(db_path, "SELECT stock FROM products WHERE id = 2") == [(0,)]


def test_erreur_en_cours_de_commande_annule_le_stock(db_path, monkeypatch):
    conn = connect(db_path)
    conn.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (1,2,2)")
    conn.commit()

    def boom(*a, **k):
        raise RuntimeError("panne")
    monkeypatch.setattr(checkout, "compute_totals", boom)
    try:
        checkout.place_order(conn, 1, INFO)
    except RuntimeError:
        pass
    conn.close()
    assert rows(db_path, "SELECT stock FROM products WHERE id = 2") == [(14,)]      # la transaction a été annulée
    assert rows(db_path, "SELECT COUNT(*) FROM orders") == [(0,)]
