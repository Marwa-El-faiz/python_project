"""B4 : tunnel de commande simulé, confirmation, « Mes commandes », suivi, pages statiques, aucun lien mort."""
import re

from conftest import ajax, csrf, login, rows

ADDRESS = {"full_name": "Yasmine El Mansouri", "address": "12 rue des Orangers", "city": "Tétouan", "phone": "0612345678"}


def fill_cart(c, pid=2, times=1):
    for _ in range(times):
        c.post("/cart/add/%d" % pid, headers=ajax(c))


def step(c, path, **data):
    return c.post(path, data={"csrf_token": csrf(c, path), **data})


def commande_complete(c, delivery="standard"):
    assert step(c, "/checkout/address", **ADDRESS).status_code == 302
    assert step(c, "/checkout/delivery", delivery=delivery).status_code == 302
    return step(c, "/checkout/payment", accept_terms="1")


def test_checkout_exige_connexion(client):
    assert "/login" in client.get("/checkout/address").headers["Location"]


def test_panier_vide_renvoie_au_panier(logged):
    r = logged.get("/checkout/address", follow_redirects=True)
    assert "panier est vide" in r.get_data(as_text=True)


def test_parcours_complet_cree_la_commande(logged, db_path):
    fill_cart(logged, 2, 1)
    r = commande_complete(logged)
    assert r.status_code == 302 and "/confirmation" in r.headers["Location"]
    (oid, total, shipping, status, city, delivery), = rows(db_path, "SELECT id,total,shipping,status,city,delivery FROM orders")
    assert (total, shipping, status, city, delivery) == (240 + 35, 35, "Confirmée", "Tétouan", "standard")
    assert rows(db_path, "SELECT product_id, quantity, unit_price FROM order_items") == [(2, 1, 240.0)]
    assert rows(db_path, "SELECT * FROM cart_items") == []                    # panier vidé
    assert rows(db_path, "SELECT stock FROM products WHERE id = 2") == [(13,)]  # stock décrémenté (14 → 13)
    page = logged.get("/orders/%d/confirmation" % oid).get_data(as_text=True)
    assert "VIS-%05d" % oid in page and "Aucun paiement" in page


def test_etapes_dans_l_ordre(logged):
    fill_cart(logged)
    assert "/checkout/address" in logged.get("/checkout/delivery").headers["Location"]
    assert "/checkout/address" in logged.get("/checkout/payment").headers["Location"]
    step(logged, "/checkout/address", **ADDRESS)
    assert "/checkout/delivery" in logged.get("/checkout/payment").headers["Location"]


def test_adresse_invalide_refusee_avec_messages(logged):
    fill_cart(logged)
    r = step(logged, "/checkout/address", full_name="", address="x", city="", phone="abc")
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and 'role="alert"' in html and "numéro de téléphone valide" in html


def test_livraison_express_et_code_promo(logged, db_path):
    fill_cart(logged, 3)
    logged.post("/cart/promo", data={"code": "BIENVENUE10", "csrf_token": csrf(logged)})
    commande_complete(logged, "express")
    assert rows(db_path, "SELECT total, shipping, discount, promo_code, delivery FROM orders") == \
        [(180 - 18 + 70, 70, 18, "BIENVENUE10", "express")]


def test_livraison_standard_offerte_au_dela_du_seuil(logged, db_path):
    fill_cart(logged, 2, 3)                                                    # 720 MAD
    commande_complete(logged)
    assert rows(db_path, "SELECT shipping, total FROM orders") == [(0, 720)]


def test_paiement_est_explicitement_fictif_et_sans_champ_carte(logged):
    fill_cart(logged)
    step(logged, "/checkout/address", **ADDRESS)
    step(logged, "/checkout/delivery", delivery="standard")
    html = logged.get("/checkout/payment").get_data(as_text=True)
    assert "Paiement fictif" in html and "aucune somme n’est débitée" in html
    assert 'name="card' not in html and 'autocomplete="cc-' not in html      # on ne collecte aucune donnée bancaire


def test_mes_commandes_et_suivi_par_statut(logged, db_path):
    fill_cart(logged)
    commande_complete(logged)
    assert "VIS-00001" in logged.get("/orders").get_data(as_text=True)
    page = logged.get("/orders/1").get_data(as_text=True)
    assert page.count('class="done"') == 1 and "Confirmée" in page
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE orders SET status = 'Expédiée'")
    conn.commit()
    conn.close()
    assert logged.get("/orders/1").get_data(as_text=True).count('class="done"') == 3


def test_on_ne_voit_pas_la_commande_d_un_autre(client, db_path):
    import sqlite3
    from werkzeug.security import generate_password_hash
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO users (id,name,email,password_hash) VALUES (2,'Autre','autre@email.ma',?)", (generate_password_hash("x12345"),))
    conn.execute("INSERT INTO orders (id,user_id,total) VALUES (9,2,100)")
    conn.commit()
    conn.close()
    login(client)
    assert client.get("/orders/9").status_code == 404
    assert client.get("/orders/9/confirmation").status_code == 404


def test_post_sans_jeton_csrf_refuse(logged):
    fill_cart(logged)
    assert logged.post("/checkout/address", data=ADDRESS).status_code == 400


def test_pages_statiques(client):
    for path, mot in (("/aide", "Besoin d’aide"), ("/livraison", "Livraison et retours"), ("/conditions", "Conditions d’utilisation")):
        r = client.get(path)
        assert r.status_code == 200 and mot in r.get_data(as_text=True)


def test_aucun_lien_mort_dans_le_pied_de_page_ni_le_panier(logged):
    fill_cart(logged)
    for path in ("/", "/cart", "/aide", "/account"):
        html = logged.get(path).get_data(as_text=True)
        assert not re.search(r'href="#"', html), path
        assert "newsletter" not in html
    for href in set(re.findall(r'href="(/[^"#]*)"', logged.get("/").get_data(as_text=True))):
        if href.startswith(("/static", "/dataset")):
            continue
        assert logged.get(href).status_code in (200, 302), href
