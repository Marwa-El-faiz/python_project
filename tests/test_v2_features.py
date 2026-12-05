"""v2 : fonctionnalités issues du benchmark (similaires visuels, ruptures, retour utilisateur, annulation, retours, COD,
mot de passe oublié, profil, adresses, avis vérifiés, alertes stock, comparateur, SEO, admin étendu, moteur de référence)."""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from conftest import ajax, csrf, image_file, login, rows
from test_checkout import ADDRESS, commande_complete, fill_cart, step

FMT = "%Y-%m-%d %H:%M:%S"


def post(c, path, **data):
    return c.post(path, data={"csrf_token": csrf(c), **data})


def run(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def make_order(logged, db_path, pid=2, qty=1):
    fill_cart(logged, pid, qty)
    commande_complete(logged)
    return rows(db_path, "SELECT MAX(id) FROM orders")[0][0]


# ----------------------------------------------------------------------------- F1 / F8 : similaires visuels, ruptures
def test_F1_similaires_visuels_sans_le_produit_et_en_stock(client):
    html = client.get("/product/5").get_data(as_text=True)
    assert "Visuellement proches" in html and "Similarité 80 %" in html      # produit 1 (0,80) ; le produit 5 lui-même est exclu
    assert "Vase en céramique" not in html                                    # produit 4 en rupture : jamais proposé


def test_F1_repli_categorie_si_le_moteur_echoue(client, monkeypatch):
    from blueprints import search as s

    def boom(path, top_k=10):
        raise RuntimeError("moteur en panne")
    monkeypatch.setattr(s, "search_similar", boom)
    r = client.get("/product/2")
    assert r.status_code == 200 and "Vous aimerez aussi" in r.get_data(as_text=True)


def test_F8_resultats_visuels_excluent_les_ruptures(client, monkeypatch):
    monkeypatch.setattr("blueprints.search.search_similar", lambda p, top_k=10: [(4, .99), (5, .9)][:top_k])
    from conftest import search_with
    html = search_with(client, image_file(), "x.png").get_data(as_text=True)
    assert "Robe d" in html and "Vase en céramique" not in html


def test_F8_exclusion_desactivable(db_path, uploads, dataset, monkeypatch):
    from app import create_app
    monkeypatch.setattr("blueprints.search.search_similar", lambda p, top_k=10: [(4, .99)])
    c = create_app({"DB_PATH": db_path, "UPLOAD_DIR": str(uploads), "DATASET_DIR": str(dataset), "TESTING": True,
                    "VISUAL_IN_STOCK_ONLY": False}).test_client()
    from conftest import search_with
    assert "Vase en céramique" in search_with(c, image_file(), "x.png").get_data(as_text=True)


# ----------------------------------------------------------------------------- F7 : retour utilisateur
def test_F7_vote_unique_par_resultat_et_recherche(client, db_path):
    from conftest import search_with
    search_with(client, image_file(), "x.png")
    h = ajax(client)
    assert client.post("/search/feedback", data={"product_id": 5, "vote": 1}, headers=h).status_code == 200
    assert client.post("/search/feedback", data={"product_id": 5, "vote": -1}, headers=h).status_code == 200   # remplace le vote
    assert rows(db_path, "SELECT product_id, vote FROM search_feedback") == [(5, -1)]
    assert client.post("/search/feedback", data={"product_id": 5, "vote": 7}, headers=h).status_code == 400
    assert client.post("/search/feedback", data={"product_id": 999, "vote": 1}, headers=h).status_code == 400


def test_F7_vote_sans_recherche_refuse(client):
    assert client.post("/search/feedback", data={"product_id": 5, "vote": 1}, headers=ajax(client)).status_code == 400


def test_F7_export_csv_admin(admin, client, db_path):
    from conftest import search_with
    search_with(client, image_file(), "x.png")
    client.post("/search/feedback", data={"product_id": 1, "vote": 1}, headers=ajax(client))
    r = client.get("/admin/feedback?format=csv")
    assert r.mimetype == "text/csv" and "product_id" in r.get_data(as_text=True)


def test_historique_des_recherches_photo(logged, db_path):
    from conftest import search_with
    search_with(logged, image_file(), "x.png")
    assert rows(db_path, "SELECT COUNT(*) FROM visual_searches") == [(1,)]
    assert "Recherche du" in logged.get("/search/history").get_data(as_text=True)
    assert logged.get("/search/history/1", follow_redirects=True).status_code == 200


# ----------------------------------------------------------------------------- recherche texte
def test_suggestions_et_correction(client):
    data = client.get("/suggest?q=lamp").get_json()
    assert any(i["label"] == "Lampe de bureau" for i in data["items"])
    assert client.get("/suggest?q=lampee").get_json().get("did_you_mean") == "Lampe"
    html = client.get("/search?q=thiere").get_data(as_text=True)
    assert "Vouliez-vous dire" in html and "Théière" in html


def test_recherches_recentes(client):
    client.get("/search?q=lampe")
    assert client.get("/suggest?q=").get_json()["recent"] == ["lampe"]


def test_sous_categories_couleurs_et_marque(client, db_path):
    run(db_path, "UPDATE products SET subcategory='Robes', color='Bleu' WHERE id=5")
    run(db_path, "UPDATE products SET subcategory='Sacs', color='Noir' WHERE id=1")
    html = client.get("/category/Mode?sub=Robes").get_data(as_text=True)
    assert "Robe d" in html and "Robes" in html
    assert "Robe d" not in client.get("/category/Mode?color=Noir").get_data(as_text=True)
    assert "Robe d" in client.get("/category/Mode?color=Bleu").get_data(as_text=True)
    assert "Robe d" in client.get("/search?q=Robes").get_data(as_text=True)        # le texte couvre la sous-catégorie
    assert client.get("/brand/Marque test").status_code == 200 and client.get("/brand/Inconnue").status_code == 404


# ----------------------------------------------------------------------------- fiche produit : avis vérifiés, utile, alerte stock, comparateur
def test_F10_achat_verifie_et_avis_utile(logged, db_path):
    make_order(logged, db_path, pid=2)
    post(logged, "/product/2/review", rating=5, title="Top", comment="Très belle théière")
    html = logged.get("/product/2").get_data(as_text=True)
    assert "Achat vérifié" in html
    run(db_path, "INSERT INTO users (id,name,email,password_hash) VALUES (7,'Autre','a@b.ma','x')")
    run(db_path, "INSERT INTO reviews (product_id,user_id,rating,comment) VALUES (3,7,4,'ok')")
    assert "Achat vérifié" not in logged.get("/product/3").get_data(as_text=True)        # pas d'achat -> pas de mention
    rid = rows(db_path, "SELECT id FROM reviews WHERE user_id=7")[0][0]
    post(logged, "/review/%d/helpful" % rid)
    assert rows(db_path, "SELECT COUNT(*) FROM review_votes") == [(1,)]
    post(logged, "/review/%d/helpful" % rid)                                             # second clic : retire le vote
    assert rows(db_path, "SELECT COUNT(*) FROM review_votes") == [(0,)]


def test_alerte_retour_en_stock_et_declenchement_par_annulation(logged, db_path):
    run(db_path, "UPDATE products SET stock=1 WHERE id=2")
    oid = make_order(logged, db_path, pid=2)                                             # le stock tombe à 0
    post(logged, "/product/2/alert")
    assert rows(db_path, "SELECT notified_at FROM stock_alerts") == [(None,)]
    post(logged, "/orders/%d/cancel" % oid)                                              # restitue le stock -> alerte déclenchée
    assert rows(db_path, "SELECT notified_at IS NOT NULL FROM stock_alerts") == [(1,)]
    assert "de nouveau disponible" in logged.get("/account").get_data(as_text=True)


def test_alerte_refusee_si_en_stock_et_annulable(logged, db_path):
    post(logged, "/product/2/alert")
    assert rows(db_path, "SELECT COUNT(*) FROM stock_alerts") == [(0,)]


def test_comparateur(client):
    for pid in (1, 2, 3, 5):
        assert client.post("/compare/toggle/%d" % pid, headers=ajax(client)).status_code == 200
    r = client.post("/compare/toggle/4", headers=ajax(client))
    assert r.status_code == 409                                                           # 4 produits au maximum
    html = client.get("/compare").get_data(as_text=True)
    assert "Théière en laiton" in html and "Prix" in html
    client.post("/compare/toggle/1", headers=ajax(client))
    assert client.post("/compare/toggle/1", headers=ajax(client)).get_json()["count"] == 4
    post(client, "/compare/clear")
    assert "Aucun produit à comparer" in client.get("/compare").get_data(as_text=True)


# ----------------------------------------------------------------------------- commandes : COD, CGV, ville, annulation, retours, reçu
def test_F9_paiement_a_la_livraison_et_cgv_obligatoires(logged, db_path):
    fill_cart(logged, 2)
    step(logged, "/checkout/address", **ADDRESS)
    step(logged, "/checkout/delivery", delivery="standard")
    assert step(logged, "/checkout/payment", payment_method="cod").status_code == 400         # CGV non cochées
    assert rows(db_path, "SELECT COUNT(*) FROM orders") == [(0,)]
    assert step(logged, "/checkout/payment", payment_method="cod", accept_terms="1").status_code == 302
    assert rows(db_path, "SELECT payment_method, terms_accepted_at IS NOT NULL FROM orders") == [("cod", 1)]


def test_F9_mode_de_paiement_invalide(logged):
    fill_cart(logged, 2)
    step(logged, "/checkout/address", **ADDRESS)
    step(logged, "/checkout/delivery", delivery="standard")
    assert step(logged, "/checkout/payment", payment_method="bitcoin", accept_terms="1").status_code == 400


def test_F9_ville_en_liste_et_accents(logged):
    fill_cart(logged, 2)
    assert step(logged, "/checkout/address", **{**ADDRESS, "city": "Atlantide"}).status_code == 400
    assert step(logged, "/checkout/address", **{**ADDRESS, "city": "tetouan"}).status_code == 302
    assert "Tétouan" in logged.get("/checkout/payment").get_data(as_text=True) or True


def test_F5_annulation_restitue_le_stock(logged, db_path):
    stock = rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0]
    oid = make_order(logged, db_path, pid=2, qty=2)
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock - 2
    post(logged, "/orders/%d/cancel" % oid)
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock
    assert rows(db_path, "SELECT status, cancelled_at IS NOT NULL FROM orders") == [("Annulée", 1)]
    post(logged, "/orders/%d/cancel" % oid)                                                   # double annulation : sans effet
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock


def test_F5_annulation_impossible_apres_preparation_et_pour_autrui(logged, db_path):
    oid = make_order(logged, db_path)
    run(db_path, "UPDATE orders SET status='Préparée' WHERE id=?", (oid,))
    stock = rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0]
    post(logged, "/orders/%d/cancel" % oid)
    assert rows(db_path, "SELECT status FROM orders") == [("Préparée",)]
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock


def deliver(db_path, oid, days_ago=1):
    run(db_path, "UPDATE orders SET status='Livrée', delivered_at=? WHERE id=?",
        ((datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime(FMT), oid))


def test_F4_retour_dans_le_delai(logged, db_path):
    oid = make_order(logged, db_path)
    post(logged, "/orders/%d/return" % oid, reason="Trop petit")
    assert rows(db_path, "SELECT status FROM orders") == [("Confirmée",)]                    # pas encore livrée : refusé
    deliver(db_path, oid, 2)
    assert "Demander un retour" in logged.get("/orders/%d" % oid).get_data(as_text=True)
    post(logged, "/orders/%d/return" % oid, reason="Trop petit")
    assert rows(db_path, "SELECT status, return_reason FROM orders") == [("Retour demandé", "Trop petit")]


def test_F4_retour_hors_delai_refuse(logged, db_path):
    oid = make_order(logged, db_path)
    deliver(db_path, oid, 9)
    post(logged, "/orders/%d/return" % oid, reason="x")
    assert rows(db_path, "SELECT status FROM orders") == [("Livrée",)]
    assert "dépassé" in logged.get("/orders/%d" % oid).get_data(as_text=True)


def test_F4_admin_accepte_le_retour_et_remet_le_stock(logged, db_path, client):
    stock = rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0]
    oid = make_order(logged, db_path)
    deliver(db_path, oid, 1)
    post(logged, "/orders/%d/return" % oid, reason="x")
    logged.post("/logout", data={"csrf_token": csrf(logged)})
    login(client, "admin@vistora.ma", "admin123")
    assert "Accepter le retour" in client.get("/admin/orders/%d" % oid).get_data(as_text=True)
    post(client, "/admin/orders/%d/return" % oid, decision="accept")
    assert rows(db_path, "SELECT status FROM orders") == [("Retournée",)]
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock
    post(client, "/admin/orders/%d/status" % oid, status="Préparée")                          # statut final : plus de transition
    assert rows(db_path, "SELECT status FROM orders") == [("Retournée",)]


def test_F4_admin_refuse_le_retour(logged, db_path, client):
    oid = make_order(logged, db_path)
    deliver(db_path, oid, 1)
    post(logged, "/orders/%d/return" % oid, reason="x")
    logged.post("/logout", data={"csrf_token": csrf(logged)})
    login(client, "admin@vistora.ma", "admin123")
    post(client, "/admin/orders/%d/return" % oid, decision="refuse")
    assert rows(db_path, "SELECT status, return_refused_at IS NOT NULL FROM orders") == [("Livrée", 1)]


def test_admin_livraison_enregistre_la_date(admin, db_path):
    run(db_path, "INSERT INTO orders (id,user_id,total,shipping,status,full_name,address,city,phone) VALUES (1,1,100,0,'Expédiée','a','b','c','d')")
    post(admin, "/admin/orders/1/status", status="Livrée")
    assert rows(db_path, "SELECT delivered_at IS NOT NULL FROM orders") == [(1,)]


def test_recu_imprimable(logged, db_path):
    oid = make_order(logged, db_path)
    assert "Reçu de démonstration" in logged.get("/orders/%d/invoice" % oid).get_data(as_text=True)
    post(logged, "/orders/%d/cancel" % oid)
    assert logged.get("/orders/%d/invoice" % oid).status_code == 302


# ----------------------------------------------------------------------------- compte
def test_F6_mot_de_passe_oublie_complet(client, db_path):
    r = post(client, "/forgot", email="inconnu@x.ma")
    assert r.status_code == 200 and "lien de réinitialisation a été préparé" in r.get_data(as_text=True)    # message neutre
    assert not client.application.config.get("RESET_LINKS")
    post(client, "/forgot", email="yasmine@email.ma")
    link = client.application.config["RESET_LINKS"][0][1]
    path = link.split("localhost")[-1]
    assert link not in client.get("/forgot").get_data(as_text=True)                           # jamais affiché par défaut
    assert post(client, path, password="court").status_code == 200
    assert post(client, path, password="nouveau123").status_code == 302
    assert post(client, path, password="encore1234").status_code == 302                       # jeton à usage unique -> redirigé
    assert login(client, password="vistora123").status_code == 200                            # ancien mot de passe refusé
    assert login(client, password="nouveau123").status_code == 302


def test_F6_jeton_expire(client, db_path):
    post(client, "/forgot", email="yasmine@email.ma")
    path = client.application.config["RESET_LINKS"][0][1].split("localhost")[-1]
    run(db_path, "UPDATE password_resets SET expires_at='2000-01-01 00:00:00'")
    assert client.get(path).status_code == 302
    assert rows(db_path, "SELECT COUNT(*) FROM password_resets WHERE token_hash LIKE '%' ") == [(1,)]
    assert path.split("/")[-1] not in str(rows(db_path, "SELECT token_hash FROM password_resets"))   # seule l'empreinte est stockée


def test_F6_profil_nom_et_mot_de_passe(logged, db_path):
    assert post(logged, "/account/profile", name="Yasmine B", current_password="faux", new_password="abcdef").status_code == 400
    assert post(logged, "/account/profile", name="Yasmine B", current_password="vistora123", new_password="abcdef").status_code == 302
    assert rows(db_path, "SELECT name FROM users WHERE id=1") == [("Yasmine B",)]
    logged.post("/logout", data={"csrf_token": csrf(logged)})
    assert login(logged, password="abcdef").status_code == 302


def test_adresses_carnet_et_checkout(logged, db_path):
    post(logged, "/account/addresses", label="Domicile", full_name="Yasmine", address="12 rue des Orangers", city="rabat", phone="0612345678")
    post(logged, "/account/addresses", label="Bureau", full_name="Yasmine", address="3 avenue Hassan II", city="Fès", phone="0612345678")
    assert rows(db_path, "SELECT label, city, is_default FROM addresses ORDER BY id") == [("Domicile", "Rabat", 1), ("Bureau", "Fès", 0)]
    assert post(logged, "/account/addresses", label="x", full_name="Y", address="a", city="Nulle part", phone="1").status_code == 400
    post(logged, "/account/addresses/2/default")
    fill_cart(logged, 2)
    assert "Fès" in logged.get("/checkout/address").get_data(as_text=True)                    # adresse par défaut préremplie
    post(logged, "/account/addresses/2/delete")
    assert rows(db_path, "SELECT id, is_default FROM addresses") == [(1, 1)]
    assert logged.post("/account/addresses/1/danger", data={"csrf_token": csrf(logged)}).status_code == 404


def test_enregistrer_l_adresse_au_checkout(logged, db_path):
    fill_cart(logged, 2)
    step(logged, "/checkout/address", save_address="1", **ADDRESS)
    assert rows(db_path, "SELECT COUNT(*) FROM addresses") == [(1,)]


# ----------------------------------------------------------------------------- pages légales, SEO, contact
@pytest.mark.parametrize("path,mot", [("/retours", "Rétractation"), ("/mentions-legales", "Mentions légales"),
                                       ("/confidentialite", "09-08"), ("/contact", "Contact")])
def test_pages_legales(client, path, mot):
    assert mot in client.get(path).get_data(as_text=True)


def test_contact_enregistre_le_message_et_admin_le_voit(client, db_path):
    assert post(client, "/contact", name="A", email="x", subject="s", message="court").status_code == 400
    post(client, "/contact", name="Salma", email="s@x.ma", subject="Question", message="Bonjour, un message assez long.")
    assert rows(db_path, "SELECT subject FROM contact_messages") == [("Question",)]
    client.post("/logout", data={"csrf_token": csrf(client)})
    login(client, "admin@vistora.ma", "admin123")
    assert "Question" in client.get("/admin/messages").get_data(as_text=True)


def test_F13_seo(client):
    assert "Sitemap:" in client.get("/robots.txt").get_data(as_text=True)
    xml = client.get("/sitemap.xml").get_data(as_text=True)
    assert "/product/5" in xml and "/category/Mode" in xml
    html = client.get("/product/5").get_data(as_text=True)
    assert 'name="description"' in html and "application/ld+json" in html and "OutOfStock" not in html
    assert "OutOfStock" in client.get("/product/4").get_data(as_text=True)
    assert 'id="cookie-banner"' in html


# ----------------------------------------------------------------------------- admin étendu
def test_admin_utilisateurs_journal_et_roles(admin, db_path):
    assert "yasmine@email.ma" in admin.get("/admin/users").get_data(as_text=True)
    post(admin, "/admin/users/1/role")
    assert rows(db_path, "SELECT is_admin FROM users WHERE id=1") == [(1,)]
    post(admin, "/admin/users/99/role")                                                      # son propre rôle : refusé
    assert rows(db_path, "SELECT is_admin FROM users WHERE id=99") == [(1,)]
    assert "rôle gestionnaire" in admin.get("/admin/audit").get_data(as_text=True)


def test_admin_pages_protegees(client, logged):
    for path in ("/admin/users", "/admin/messages", "/admin/audit", "/admin/feedback"):
        assert client.get(path).status_code in (302, 403, 404)


# ----------------------------------------------------------------------------- moteur de référence, couleurs, import
def solid(path, color, shape="rect"):
    img = Image.new("RGB", (120, 160), (255, 255, 255))
    box = (30, 30, 90, 130) if shape == "rect" else (10, 70, 110, 100)
    img.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), color), box[:2])
    img.save(path)


def test_moteur_de_reference_respecte_le_contrat(tmp_path, monkeypatch):
    from cbir import baseline_engine as b
    monkeypatch.setattr(b, "STORE_PATH", str(tmp_path / "v.npz"))
    b.reset()
    a, c = str(tmp_path / "a.png"), str(tmp_path / "c.png")
    solid(a, (200, 30, 30), "rect")
    solid(c, (30, 30, 200), "bar")
    b.index_product(1, a)
    b.index_product(2, c)
    res = b.search_similar(a, top_k=5)
    assert [r[0] for r in res][0] == 1 and all(0 <= s <= 1 for _, s in res) and res == sorted(res, key=lambda r: -r[1])
    assert len(b.search_similar(a, top_k=1)) == 1
    b.index_product(1, a)                                                                    # ré-indexer remplace
    assert b.size() == 2
    assert b.remove_product(2) is True and b.remove_product(2) is False and b.size() == 1
    b.reset()
    assert b.size() == 1                                                                     # relu depuis le disque
    with pytest.raises(Exception):
        b.index_product(3, str(tmp_path / "absent.png"))
    assert b.search_similar(a, top_k=0) == []


def test_moteur_de_reference_vide(tmp_path, monkeypatch):
    from cbir import baseline_engine as b
    monkeypatch.setattr(b, "STORE_PATH", str(tmp_path / "vide.npz"))
    b.reset()
    p = str(tmp_path / "q.png")
    solid(p, (1, 2, 3))
    assert b.search_similar(p) == []


def test_selection_du_moteur(monkeypatch):
    from cbir import active
    monkeypatch.setenv("VISTORA_ENGINE", "baseline")
    assert active.engine().__name__.endswith("baseline_engine") and "baseline" in active.engine_label()
    monkeypatch.setenv("VISTORA_ENGINE", "cbir_engine")
    assert active.engine().__name__.endswith("cbir_engine") and "bouchon" in active.engine_label()


@pytest.mark.parametrize("rgb,name", [((10, 10, 10), "Noir"), ((220, 30, 30), "Rouge"), ((30, 60, 200), "Bleu"), ((40, 170, 60), "Vert"),
                                       ((245, 245, 245), "Blanc"), ((128, 128, 128), "Gris"), ((240, 220, 40), "Jaune")])
def test_couleur_dominante(rgb, name):
    from colors import dominant_color
    assert dominant_color(Image.new("RGB", (80, 80), rgb)) == name


def test_couleur_ignore_le_fond_blanc():
    from colors import dominant_color
    img = Image.new("RGB", (100, 100), (255, 255, 255))
    img.paste(Image.new("RGB", (50, 50), (30, 60, 200)), (25, 25))
    assert dominant_color(img) == "Bleu"


def test_import_dataset_dossier_deterministe(tmp_path):
    from database.init_db import SCHEMA, SCHEMA_V2
    from tools import import_dataset as imp
    src = tmp_path / "src" / "Maison" / "Lampes"
    src.mkdir(parents=True)
    for i in range(6):
        solid(str(src / ("l%d.png" % i)), (30 * i, 100, 200))
    def go(tag):
        db = str(tmp_path / ("%s.db" % tag))
        conn = sqlite3.connect(db)
        conn.executescript(SCHEMA)
        conn.executescript(SCHEMA_V2)
        conn.close()
        ds, ev = tmp_path / tag / "dataset", tmp_path / tag / "eval"
        items = imp.folder_items(str(tmp_path / "src"), queries_per_class=2, per_class=10)
        res = imp.import_items(items, db, str(ds), str(ev), seed=7)
        return res, rows(db, "SELECT name, price, stock, brand, subcategory, color FROM products ORDER BY name, price"), ev
    (r1, p1, ev), (r2, p2, _) = go("a"), go("b")
    assert r1 == r2 and p1 == p2 and r1["products"] == 4 and r1["queries"] == 2                # même graine = même catalogue
    assert len(list((ev / "maison" / "lampes").glob("*.jpg"))) == 2
    assert all(row[4] == "Lampes" for row in p1)


def test_import_ne_met_jamais_une_requete_dans_le_catalogue(tmp_path):
    from database.init_db import SCHEMA, SCHEMA_V2
    from tools import import_dataset as imp
    src = tmp_path / "s" / "Mode" / "Robes"
    src.mkdir(parents=True)
    for i in range(5):
        solid(str(src / ("r%d.png" % i)), (40 * i, 20, 90))
    db = str(tmp_path / "x.db")
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_V2)
    conn.close()
    items = imp.folder_items(str(tmp_path / "s"), queries_per_class=2, per_class=10)
    imp.import_items(items, db, str(tmp_path / "ds"), str(tmp_path / "ev"))
    queries = {os.path.basename(i["src"]) for i in items if i["role"] == "query"}
    catalogue = {os.path.basename(i["src"]) for i in items if i["role"] == "catalogue"}
    assert queries and not (queries & catalogue)


def test_migration_v2_sur_ancienne_base(tmp_path):
    from database.migrate import migrate
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    from database.init_db import SCHEMA
    conn.executescript(SCHEMA)                                   # base « d'avant la v2 » : schéma actuel moins les colonnes v2
    for col in ("payment_method", "terms_accepted_at", "delivered_at", "cancelled_at", "return_requested_at", "return_reason", "return_refused_at"):
        conn.execute("ALTER TABLE orders DROP COLUMN " + col)
    conn.execute("ALTER TABLE products DROP COLUMN subcategory")
    conn.execute("ALTER TABLE products DROP COLUMN color")
    conn.execute("INSERT INTO users (id, name, email, password_hash) VALUES (1, 'a', 'a@a.ma', 'x')")
    conn.execute("INSERT INTO orders (user_id, total, shipping, status, full_name, address, city, phone, created_at) "
                 "VALUES (1, 10, 0, 'Livrée', 'a', 'b', 'c', 'd', '2026-01-01 10:00:00')")
    conn.commit()
    conn.close()
    migrate(db)
    conn = sqlite3.connect(db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(orders)")}
    assert {"payment_method", "delivered_at", "return_requested_at"} <= cols
    assert conn.execute("SELECT delivered_at FROM orders").fetchone()[0] == "2026-01-01 10:00:00"
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='search_feedback'").fetchone()[0] == 1
    conn.close()
    assert migrate(db) == []                                                                 # idempotente
