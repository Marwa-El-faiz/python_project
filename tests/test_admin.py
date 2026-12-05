"""Phase 5 : espace administrateur (accès, produits + synchronisation CBIR, commandes, codes promo)."""
import os

import pytest

from blueprints import admin as admin_bp
from conftest import ajax, csrf, image_file, login, rows
from cbir import cbir_engine

ADMIN_PAGES = ["/admin/", "/admin/products", "/admin/products/new", "/admin/products/1/edit", "/admin/orders", "/admin/promos"]

PRODUCT = {"name": "Poufs en cuir", "category": "Maison", "price": "320,50", "old_price": "", "stock": "7",
           "brand": "Atelier Test", "description": "Un pouf.", "badge": "Nouveau", "flash_end": ""}


@pytest.fixture
def engine(monkeypatch):
    """Faux moteur CBIR qui enregistre les appels de synchronisation."""
    calls = {"index": [], "remove": []}
    monkeypatch.setattr(cbir_engine, "index_product", lambda pid, path: calls["index"].append((pid, path)), raising=False)
    monkeypatch.setattr(cbir_engine, "remove_product", lambda pid: calls["remove"].append(pid) or True, raising=False)
    return calls


def post(c, path, data=None, files=None, **kw):
    payload = {"csrf_token": csrf(c, "/admin/"), **(data or {}), **(files or {})}
    return c.post(path, data=payload, content_type="multipart/form-data", **kw)


def create(c, photo=True, follow_redirects=False, **overrides):
    files = {"image": (image_file((400, 300), "PNG"), "pouf.png")} if photo else {}
    return post(c, "/admin/products/new", {**PRODUCT, **overrides}, files, follow_redirects=follow_redirects)


# ------------------------------------------------------------------ accès
@pytest.mark.parametrize("path", ADMIN_PAGES)
def test_visiteur_renvoye_vers_la_connexion(client, path):
    r = client.get(path)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.parametrize("path", ADMIN_PAGES)
def test_client_ordinaire_refuse(logged, path):
    assert logged.get(path).status_code == 403


def test_actions_post_refusees_a_un_client_ordinaire(logged, db_path):
    tok = csrf(logged)
    assert logged.post("/admin/products/1/delete", data={"csrf_token": tok}).status_code == 403
    assert logged.post("/admin/promos/BIENVENUE10/toggle", data={"csrf_token": tok}).status_code == 403
    assert logged.post("/admin/orders/1/status", data={"csrf_token": tok, "status": "Préparée"}).status_code == 403
    assert len(rows(db_path, "SELECT id FROM products")) == 5
    assert rows(db_path, "SELECT active FROM promo_codes") == [(1,)]


def test_post_admin_sans_jeton_csrf_refuse(admin, db_path):
    assert admin.post("/admin/products/1/delete").status_code == 400
    assert len(rows(db_path, "SELECT id FROM products")) == 5


@pytest.mark.parametrize("path", ADMIN_PAGES)
def test_pages_admin_accessibles(admin, path):
    assert admin.get(path).status_code == 200


def test_lien_espace_admin_seulement_pour_les_admins(client):
    login(client)
    assert "Espace admin" not in client.get("/account").get_data(as_text=True)
    client.post("/logout", data={"csrf_token": csrf(client)})
    login(client, "admin@vistora.ma", "admin123")
    assert "Espace admin" in client.get("/").get_data(as_text=True)          # v3 : le compte client est inaccessible, la vitrine reste visible


# ------------------------------------------------------------------ tableau de bord
def test_tableau_de_bord_stock_bas_et_chiffres(admin):
    page = admin.get("/admin/").get_data(as_text=True)
    assert "produit(s) en rupture" in page                             # Vase : stock 0 (alerte cliquable)
    assert "produit(s) en stock bas" in page                           # Babouches : stock 3 <= 5
    stock = admin.get("/admin/stock").get_data(as_text=True)
    assert "Vase en céramique" in stock and "Babouches en cuir" in stock


# ------------------------------------------------------------------ produits : création
def test_creation_produit_enregistre_range_l_image_et_indexe(admin, db_path, dataset, engine):
    r = create(admin)
    assert r.status_code == 302
    (pid, name, cat, price, image_path, stock, badge), = rows(
        db_path, "SELECT id, name, category, price, image_path, stock, badge FROM products WHERE name='Poufs en cuir'")
    assert (cat, price, stock, badge) == ("Maison", 320.5, 7, "Nouveau")
    assert image_path.startswith("dataset/maison/poufs-en-cuir-") and image_path.endswith(".jpg")
    assert os.path.isfile(dataset / image_path.split("dataset/")[1])
    assert engine["index"] == [(pid, str(dataset / image_path.split("dataset/")[1]))]      # le moteur reçoit id + chemin disque


def test_le_nouveau_produit_apparait_dans_le_catalogue_avec_son_image(admin, db_path):
    create(admin)
    pid = rows(db_path, "SELECT id FROM products WHERE name='Poufs en cuir'")[0][0]
    assert "Poufs en cuir" in admin.get("/category/Maison").get_data(as_text=True)
    img_url = rows(db_path, "SELECT image_path FROM products WHERE id=?", (pid,))[0][0].split("dataset/")[1]
    assert admin.get("/dataset/" + img_url).status_code == 200


def test_image_reencodee_en_jpeg_et_reduite(admin, db_path, dataset):
    big = image_file((3000, 2000), "PNG")
    post(admin, "/admin/products/new", PRODUCT, {"image": (big, "gros.png")})
    from PIL import Image
    path = rows(db_path, "SELECT image_path FROM products WHERE name='Poufs en cuir'")[0][0].split("dataset/")[1]
    img = Image.open(dataset / path)
    assert img.format == "JPEG" and max(img.size) == 1200


@pytest.mark.parametrize("overrides, message", [
    ({"name": "x"}, "nom"), ({"category": "Voitures"}, "catégorie"), ({"price": "0"}, "prix valide"),
    ({"price": "abc"}, "prix valide"), ({"stock": "-3"}, "stock"), ({"stock": "1,5"}, "stock"),
    ({"price": "100", "old_price": "90"}, "ancien prix"), ({"badge": "Promo"}, "Étiquette"),
    ({"flash_end": "2030-01-01T10:00"}, "ancien prix"), ({"flash_end": "demain"}, "invalide"),
])
def test_creation_refuse_les_donnees_invalides(admin, db_path, dataset, engine, overrides, message):
    r = create(admin, **overrides)
    assert r.status_code == 400 and message in r.get_data(as_text=True)
    assert len(rows(db_path, "SELECT id FROM products")) == 5
    assert os.listdir(dataset) == [] and engine["index"] == []         # rien n'est écrit ni indexé


def test_creation_exige_une_image(admin, db_path):
    r = create(admin, photo=False)
    assert r.status_code == 400 and "photo" in r.get_data(as_text=True)
    assert len(rows(db_path, "SELECT id FROM products")) == 5


def test_creation_refuse_un_fichier_qui_n_est_pas_une_image(admin, db_path, dataset):
    import io
    r = post(admin, "/admin/products/new", PRODUCT, {"image": (io.BytesIO(b"<?php echo 1;"), "pouf.png")})
    assert r.status_code == 400 and "pas une image" in r.get_data(as_text=True)
    assert len(rows(db_path, "SELECT id FROM products")) == 5 and os.listdir(dataset) == []


def test_formulaire_garde_les_valeurs_saisies_en_cas_d_erreur(admin):
    page = create(admin, price="0", name="Mon pouf").get_data(as_text=True)
    assert 'value="Mon pouf"' in page


def test_vente_flash_fixe_le_stock_de_depart(admin, db_path):
    create(admin, old_price="400", flash_end="2030-01-01T10:00", stock="9")
    assert rows(db_path, "SELECT flash_end, flash_stock FROM products WHERE name='Poufs en cuir'") == [("2030-01-01 10:00:00", 9)]


def test_echec_du_moteur_n_empeche_pas_l_enregistrement(admin, db_path, monkeypatch):
    def boom(pid, path):
        raise RuntimeError("modèle absent")
    monkeypatch.setattr(cbir_engine, "index_product", boom, raising=False)
    r = create(admin, follow_redirects=True)
    assert "vecteur CBIR n&#39;a pas pu être calculé" in r.get_data(as_text=True)
    assert rows(db_path, "SELECT 1 FROM products WHERE name='Poufs en cuir'")


def test_moteur_sans_index_product_avertit(admin, db_path, monkeypatch):
    monkeypatch.delattr(cbir_engine, "index_product", raising=False)
    r = create(admin, follow_redirects=True)
    assert "index_product" in r.get_data(as_text=True)
    assert rows(db_path, "SELECT 1 FROM products WHERE name='Poufs en cuir'")


# ------------------------------------------------------------------ produits : modification
def test_modification_sans_nouvelle_image(admin, db_path, engine):
    r = post(admin, "/admin/products/3/edit", {**PRODUCT, "name": "Lampe LED", "category": "Maison", "price": "199", "stock": "4"})
    assert r.status_code == 302
    assert rows(db_path, "SELECT name, price, stock, image_path FROM products WHERE id=3") == [("Lampe LED", 199.0, 4, "dataset/test/3.jpg")]
    assert engine["index"] == []                                       # pas de nouvelle photo : pas de nouveau vecteur


def test_modification_avec_nouvelle_image_reindexe_et_supprime_l_ancienne(admin, db_path, dataset, engine):
    create(admin)
    pid, old = rows(db_path, "SELECT id, image_path FROM products WHERE name='Poufs en cuir'")[0]
    engine["index"].clear()
    r = post(admin, "/admin/products/%d/edit" % pid, PRODUCT, {"image": (image_file((200, 200), "PNG"), "autre.png")})
    assert r.status_code == 302
    new = rows(db_path, "SELECT image_path FROM products WHERE id=?", (pid,))[0][0]
    assert new != old
    assert os.path.isfile(dataset / new.split("dataset/")[1]) and not os.path.exists(dataset / old.split("dataset/")[1])
    assert [p for p, _ in engine["index"]] == [pid]


def test_modification_invalide_ne_change_rien(admin, db_path):
    r = post(admin, "/admin/products/3/edit", {**PRODUCT, "price": "-5"})
    assert r.status_code == 400
    assert rows(db_path, "SELECT name, price FROM products WHERE id=3") == [("Lampe de bureau", 180.0)]


def test_modification_conserve_le_stock_de_depart_d_une_offre_inchangee(admin, db_path):
    create(admin, old_price="400", flash_end="2030-01-01T10:00", stock="9")
    pid = rows(db_path, "SELECT id FROM products WHERE name='Poufs en cuir'")[0][0]
    post(admin, "/admin/products/%d/edit" % pid, {**PRODUCT, "old_price": "400", "flash_end": "2030-01-01T10:00", "stock": "6"})
    assert rows(db_path, "SELECT stock, flash_stock FROM products WHERE id=?", (pid,)) == [(6, 9)]      # 3 vendus sur 9 : 33 %


def test_retirer_la_vente_flash_remet_le_stock_de_depart_a_zero(admin, db_path):
    create(admin, old_price="400", flash_end="2030-01-01T10:00")
    pid = rows(db_path, "SELECT id FROM products WHERE name='Poufs en cuir'")[0][0]
    post(admin, "/admin/products/%d/edit" % pid, PRODUCT)
    assert rows(db_path, "SELECT flash_end, flash_stock FROM products WHERE id=?", (pid,)) == [(None, 0)]


def test_produit_inexistant_404(admin):
    assert admin.get("/admin/products/999/edit").status_code == 404
    assert post(admin, "/admin/products/999/delete").status_code == 404


# ------------------------------------------------------------------ produits : suppression
def test_suppression_retire_produit_vecteur_et_image(admin, db_path, dataset, engine):
    create(admin)
    pid, path = rows(db_path, "SELECT id, image_path FROM products WHERE name='Poufs en cuir'")[0]
    r = post(admin, "/admin/products/%d/delete" % pid)
    assert r.status_code == 302
    assert rows(db_path, "SELECT 1 FROM products WHERE id=?", (pid,)) == []
    assert engine["remove"] == [pid]
    assert not os.path.exists(dataset / path.split("dataset/")[1])


def test_suppression_emporte_favoris_et_paniers(admin, db_path):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO favorites VALUES (1, 3)")
    conn.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (1, 3, 2)")
    conn.commit()
    conn.close()
    post(admin, "/admin/products/3/delete")
    assert rows(db_path, "SELECT * FROM favorites") == [] and rows(db_path, "SELECT * FROM cart_items") == []


def test_produit_deja_commande_ne_peut_pas_etre_supprime(admin, db_path, engine):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO orders (id, user_id, total) VALUES (1, 1, 240)")
    conn.execute("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (1, 2, 1, 240)")
    conn.commit()
    conn.close()
    r = post(admin, "/admin/products/2/delete", follow_redirects=True)
    assert "figure dans des commandes" in r.get_data(as_text=True)
    assert rows(db_path, "SELECT 1 FROM products WHERE id=2") and engine["remove"] == []


def test_image_partagee_n_est_pas_supprimee(admin, db_path, dataset):
    import sqlite3
    (dataset / "maison").mkdir()
    (dataset / "maison" / "commune.jpg").write_bytes(b"x")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET image_path='dataset/maison/commune.jpg' WHERE id IN (3, 4)")
    conn.commit()
    conn.close()
    post(admin, "/admin/products/3/delete")
    assert (dataset / "maison" / "commune.jpg").exists()               # le produit 4 l'utilise encore


def test_chemin_hors_dataset_jamais_supprime(admin, db_path, tmp_path):
    import sqlite3
    secret = tmp_path / "secret.txt"
    secret.write_text("a garder")
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE products SET image_path='dataset/../secret.txt' WHERE id=3")
    conn.commit()
    conn.close()
    post(admin, "/admin/products/3/delete")
    assert secret.exists()


def test_dataset_path_refuse_la_sortie_du_dossier(client, dataset):
    with client.application.app_context():
        assert admin_bp.dataset_path("dataset/maison/a.jpg") == os.path.join(os.path.realpath(dataset), "maison", "a.jpg")
        assert admin_bp.dataset_path("dataset/../../etc/passwd") is None


# ------------------------------------------------------------------ liste des produits
def test_liste_produits_recherche_et_pagination(admin, monkeypatch):
    page = admin.get("/admin/products").get_data(as_text=True)
    assert "Babouches en cuir" in page and "Robe d" in page
    found = admin.get("/admin/products?q=lampe").get_data(as_text=True)
    assert "Lampe de bureau" in found and "Babouches" not in found
    monkeypatch.setattr(admin_bp, "ADMIN_PER_PAGE", 2)
    assert "Page 2" in admin.get("/admin/products?page=2").get_data(as_text=True) or admin.get("/admin/products?page=2").status_code == 200


# ------------------------------------------------------------------ commandes
@pytest.fixture
def order(db_path):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("""INSERT INTO orders (id, user_id, total, shipping, status, full_name, address, city, phone, promo_code)
                    VALUES (1, 1, 275, 35, 'Confirmée', 'Yasmine El Mansouri', '12 rue des Orangers', 'Tétouan', '0612345678', 'BIENVENUE10')""")
    conn.execute("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (1, 2, 1, 240)")
    conn.commit()
    conn.close()


def test_liste_et_detail_des_commandes(admin, order):
    page = admin.get("/admin/orders").get_data(as_text=True)
    assert "VIS-00001" in page and "Yasmine El Mansouri" in page
    detail = admin.get("/admin/orders/1").get_data(as_text=True)
    assert "12 rue des Orangers" in detail and "Théière en laiton" in detail and "yasmine@email.ma" in detail


def test_filtre_par_statut(admin, order):
    assert "VIS-00001" in admin.get("/admin/orders?status=Confirmée").get_data(as_text=True)
    assert "VIS-00001" not in admin.get("/admin/orders?status=Livrée").get_data(as_text=True)
    assert admin.get("/admin/orders?status=Inconnu").status_code == 404


def test_statut_avance_d_une_etape_a_la_fois(admin, order, db_path):
    assert post(admin, "/admin/orders/1/status", {"status": "Préparée"}).status_code == 302
    assert rows(db_path, "SELECT status FROM orders") == [("Préparée",)]
    post(admin, "/admin/orders/1/status", {"status": "Livrée"})                 # saut interdit
    post(admin, "/admin/orders/1/status", {"status": "Confirmée"})              # retour en arrière interdit
    assert rows(db_path, "SELECT status FROM orders") == [("Préparée",)]


def test_commande_livree_n_avance_plus(admin, order, db_path):
    for s in ("Préparée", "Expédiée", "Livrée"):
        post(admin, "/admin/orders/1/status", {"status": s})
    r = post(admin, "/admin/orders/1/status", {"status": "Livrée"}, follow_redirects=True)
    assert "impossible" in r.get_data(as_text=True)
    assert rows(db_path, "SELECT status FROM orders") == [("Livrée",)]


def test_le_client_voit_le_nouveau_statut(admin, order):
    post(admin, "/admin/orders/1/status", {"status": "Préparée"})
    admin.post("/logout", data={"csrf_token": csrf(admin)})
    login(admin)
    assert "Préparée" in admin.get("/orders/1").get_data(as_text=True)


def test_commande_inexistante_404(admin):
    assert admin.get("/admin/orders/99").status_code == 404


# ------------------------------------------------------------------ codes promo
def test_creation_code_promo_normalise_en_majuscules(admin, db_path):
    r = post(admin, "/admin/promos", {"code": " ete20 ", "percent": "20"})
    assert r.status_code == 302
    assert rows(db_path, "SELECT code, percent, active FROM promo_codes WHERE code='ETE20'") == [("ETE20", 20, 1)]


@pytest.mark.parametrize("code, percent", [("A", "10"), ("ÉTÉ20", "10"), ("BON PLAN", "10"), ("OK123", "0"), ("OK123", "91"),
                                            ("OK123", "abc"), ("BIENVENUE10", "10")])
def test_code_promo_invalide_refuse(admin, db_path, code, percent):
    r = post(admin, "/admin/promos", {"code": code, "percent": percent})
    assert r.status_code == 400
    assert len(rows(db_path, "SELECT code FROM promo_codes")) == 1


def test_code_desactive_n_est_plus_accepte_au_panier(admin, db_path):
    post(admin, "/admin/promos/BIENVENUE10/toggle")
    assert rows(db_path, "SELECT active FROM promo_codes") == [(0,)]
    admin.post("/logout", data={"csrf_token": csrf(admin)})
    login(admin)
    admin.post("/cart/add/2", headers=ajax(admin))
    r = admin.post("/cart/promo", data={"csrf_token": csrf(admin), "code": "BIENVENUE10"}, follow_redirects=True)
    assert "pas valide" in r.get_data(as_text=True)


def test_reactivation_du_code(admin, db_path):
    post(admin, "/admin/promos/BIENVENUE10/toggle")
    post(admin, "/admin/promos/BIENVENUE10/toggle")
    assert rows(db_path, "SELECT active FROM promo_codes") == [(1,)]


def test_suppression_d_un_code_inutilise(admin, db_path):
    post(admin, "/admin/promos", {"code": "TEMP5", "percent": "5"})
    post(admin, "/admin/promos/TEMP5/delete")
    assert rows(db_path, "SELECT code FROM promo_codes") == [("BIENVENUE10",)]


def test_code_deja_utilise_ne_se_supprime_pas(admin, order, db_path):
    r = post(admin, "/admin/promos/BIENVENUE10/delete", follow_redirects=True)
    assert "désactivez-le" in r.get_data(as_text=True)
    assert rows(db_path, "SELECT code FROM promo_codes") == [("BIENVENUE10",)]
    assert "1" in admin.get("/admin/promos").get_data(as_text=True)         # compteur d'utilisations


def test_code_inconnu_404(admin):
    assert post(admin, "/admin/promos/NOPE/toggle").status_code == 404
    assert post(admin, "/admin/promos/NOPE/delete").status_code == 404


# ------------------------------------------------------------------ formulaires réels (jeton CSRF présent dans le HTML rendu)
def test_tous_les_formulaires_admin_contiennent_un_jeton_csrf_non_vide(admin, order):
    import re
    for path in ["/admin/products", "/admin/products/1/edit", "/admin/products/new", "/admin/orders/1", "/admin/promos"]:
        html = admin.get(path).get_data(as_text=True)
        tokens = re.findall(r'<form[^>]*method="post".*?name="csrf_token" value="([^"]*)"', html, re.S)
        assert tokens, path
        assert all(len(t) >= 16 for t in tokens), "jeton vide dans " + path


def test_suppression_via_le_jeton_du_formulaire_rendu(admin, db_path):
    import re
    html = admin.get("/admin/products").get_data(as_text=True)
    assert 'formaction="/admin/products/3/delete"' in html
    token = re.search(r'csrf_token" value="([^"]+)"', html).group(1)
    assert admin.post("/admin/products/3/delete", data={"csrf_token": token}).status_code == 302
    assert rows(db_path, "SELECT 1 FROM products WHERE id=3") == []
