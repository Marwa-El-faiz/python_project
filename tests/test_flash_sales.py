"""B10 : le % vendu d'une vente flash est calculé sur le stock réel, et l'offre a une vraie fin."""
import sqlite3

from conftest import ajax, csrf


def set_flash(db_path, pid, flash_stock, end_sql):
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET flash_stock = ?, flash_end = %s WHERE id = ?" % end_sql, (flash_stock, pid))
    conn.commit()
    conn.close()


def test_pourcentage_vendu_calcule_depuis_le_stock(client, db_path):
    set_flash(db_path, 1, 10, "datetime('now', '+2 days')")          # produit 1 : stock 3 sur 10 au départ
    html = client.get("/").get_data(as_text=True)
    assert "70 % vendus" in html and "3 restants" in html


def test_pourcentage_augmente_apres_un_achat(client, db_path):
    set_flash(db_path, 1, 10, "datetime('now', '+2 days')")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET stock = 2 WHERE id = 1")
    conn.commit()
    conn.close()
    assert "80 % vendus" in client.get("/").get_data(as_text=True)


def test_offre_terminee_n_est_plus_affichee(client, db_path):
    set_flash(db_path, 1, 10, "datetime('now', '-1 hour')")
    assert "Ventes flash" not in client.get("/").get_data(as_text=True)


def test_compte_a_rebours_vise_la_fin_de_l_offre(client, db_path):
    set_flash(db_path, 1, 10, "'2099-01-02 03:04:05'")
    assert 'data-end="2099-01-02T03:04:05Z"' in client.get("/").get_data(as_text=True)


def test_migration_b10_idempotente(tmp_path):
    from database.migrate import migrate
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, category TEXT, price REAL, old_price REAL,
        image_path TEXT, stock INTEGER, sold_percent INTEGER DEFAULT 0);
        CREATE TABLE reviews (id INTEGER PRIMARY KEY, user_id INT, product_id INT);
        CREATE TABLE favorites (user_id INT, product_id INT); CREATE TABLE cart_items (user_id INT);
        CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INT);
        INSERT INTO products VALUES (1,'a','Mode',10,20,'x',3,70);""")
    conn.commit()
    conn.close()
    assert any("B10" in step for step in migrate(path))
    assert migrate(path) == []
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT flash_stock FROM products").fetchone() == (10,)     # 3 restants = 30 % de 10
    assert conn.execute("SELECT flash_end IS NOT NULL FROM products").fetchone() == (1,)
