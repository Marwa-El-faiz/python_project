"""Panier, code promo, favoris, avis."""
from conftest import ajax, csrf, rows


def test_panier_anonyme_redirige_vers_connexion(client):
    r = client.get("/cart")
    assert r.status_code == 302 and "/login?next=/cart" in r.headers["Location"]


def test_ajout_au_panier(logged):
    assert logged.post("/cart/add/2", headers=ajax(logged)).get_json() == {"count": 1}
    assert "Théière en laiton" in logged.get("/cart").get_data(as_text=True)


def test_quantite_plafonnee_au_stock(logged, db_path):
    for _ in range(6):                                              # produit 1 : stock = 3
        logged.post("/cart/add/1", headers=ajax(logged))
    assert rows(db_path, "SELECT quantity FROM cart_items WHERE product_id=1") == [(3,)]


def test_produit_en_rupture_refuse(logged):
    r = logged.post("/cart/add/4", headers=ajax(logged))
    assert r.status_code == 409 and "rupture" in r.get_json()["error"]


def test_suppression_du_panier(logged, db_path):
    logged.post("/cart/add/2", headers=ajax(logged))
    (item_id,), = rows(db_path, "SELECT id FROM cart_items")
    logged.post("/cart/remove/%d" % item_id, data={"csrf_token": csrf(logged)})
    assert rows(db_path, "SELECT * FROM cart_items") == []


def test_modification_quantite(logged, db_path):
    logged.post("/cart/add/2", headers=ajax(logged))
    (item_id,), = rows(db_path, "SELECT id FROM cart_items")
    logged.post("/cart/update/%d" % item_id, data={"delta": 1, "csrf_token": csrf(logged)})
    assert rows(db_path, "SELECT quantity FROM cart_items") == [(2,)]


def test_code_promo_valide_et_invalide(logged):
    logged.post("/cart/add/2", headers=ajax(logged))
    ok = logged.post("/cart/promo", data={"code": "bienvenue10", "csrf_token": csrf(logged)}, follow_redirects=True)
    assert "Code appliqué" in ok.get_data(as_text=True)
    ko = logged.post("/cart/promo", data={"code": "ZZZ", "csrf_token": csrf(logged)}, follow_redirects=True)
    assert "pas valide" in ko.get_data(as_text=True)


def test_livraison_offerte_au_dela_de_500(logged):
    for _ in range(3):
        logged.post("/cart/add/2", headers=ajax(logged))            # 3 × 240 = 720 MAD
    assert "Offerte" in logged.get("/cart").get_data(as_text=True)


def test_favori_bascule(logged):
    assert logged.post("/favorite/2", headers=ajax(logged)).get_json() == {"liked": True}
    assert "Théière" in logged.get("/favorites").get_data(as_text=True)
    assert logged.post("/favorite/2", headers=ajax(logged)).get_json() == {"liked": False}


def test_favori_anonyme_demande_connexion(client):
    r = client.post("/favorite/2", headers={"X-CSRF-Token": csrf(client), "X-Requested-With": "fetch"})
    assert r.status_code == 401 and "/login" in r.get_json()["login"]


def test_avis_publie(logged):
    r = logged.post("/product/2/review", data={"rating": "4", "title": "Top", "comment": "Très belle théière",
                                               "csrf_token": csrf(logged)}, follow_redirects=True)
    assert "Très belle théière" in r.get_data(as_text=True)
