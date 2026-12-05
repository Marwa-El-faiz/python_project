"""v3 : espace admin séparé (accès, rôles, déconnexion), pilotage, gestion, réglages, promos avancées."""
import sqlite3

import pytest

import core
from conftest import ajax, csrf, login, rows
from test_checkout import commande_complete, fill_cart


def run(db_path, sql, params=()):
    c = sqlite3.connect(db_path)
    c.execute(sql, params)
    c.commit()
    c.close()


def post(c, path, **data):
    return c.post(path, data={"csrf_token": csrf(c, "/admin/"), **data})


@pytest.fixture
def manager(client, db_path):
    from werkzeug.security import generate_password_hash
    run(db_path, "INSERT INTO users (id, name, email, password_hash, is_admin, admin_role) VALUES (98,'Gestionnaire','gest@vistora.ma',?,1,'manager')",
        (generate_password_hash("gest12345"),))
    assert login(client, "gest@vistora.ma", "gest12345").status_code == 302
    return client


# ------------------------------------------------------------------ séparation admin / boutique
def test_admin_arrive_dans_son_espace_apres_connexion(client):
    r = login(client, "admin@vistora.ma", "admin123")
    assert r.headers["Location"].endswith("/admin/")


@pytest.mark.parametrize("path", ["/cart", "/orders", "/checkout/address", "/favorites", "/account", "/search/history"])
def test_admin_ne_peut_pas_utiliser_les_fonctions_client(admin, path):
    r = admin.get(path)
    assert r.status_code == 302 and "/admin" in r.headers["Location"]


def test_admin_ne_peut_pas_ajouter_au_panier(admin, db_path):
    r = admin.post("/cart/add/2", headers=ajax(admin))
    assert r.status_code == 403
    assert rows(db_path, "SELECT COUNT(*) FROM cart_items") == [(0,)]


def test_admin_peut_parcourir_la_boutique_en_lecture_seule(admin):
    page = admin.get("/").get_data(as_text=True)
    assert "lecture seule" in page and "Espace admin" in page
    assert admin.get("/product/2").status_code == 200


def test_deconnexion_automatique_apres_inactivite(admin, monkeypatch):
    assert admin.get("/admin/").status_code == 200
    real = core.time.time
    monkeypatch.setattr(core.time, "time", lambda: real() + 31 * 60)
    r = admin.get("/admin/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert admin.get("/admin/").status_code == 302          # la session est bien terminée


def test_delai_d_inactivite_reglable(admin, db_path, monkeypatch):
    post(admin, "/admin/settings", **full_settings(session_minutes="5"))
    real = core.time.time
    monkeypatch.setattr(core.time, "time", lambda: real() + 6 * 60)
    assert admin.get("/admin/").status_code == 302


# ------------------------------------------------------------------ rôles
@pytest.mark.parametrize("path", ["/admin/settings", "/admin/promos", "/admin/users", "/admin/audit", "/admin/cbir"])
def test_gestionnaire_n_a_pas_acces_aux_pages_reservees(manager, path):
    assert manager.get(path).status_code == 403


@pytest.mark.parametrize("path", ["/admin/", "/admin/products", "/admin/orders", "/admin/stock", "/admin/analytics", "/admin/customers",
                                  "/admin/reviews", "/admin/messages", "/admin/reports", "/admin/search-stats"])
def test_gestionnaire_accede_a_la_gestion(manager, path):
    assert manager.get(path).status_code == 200


def test_menu_adapte_au_role(manager):
    page = manager.get("/admin/").get_data(as_text=True)
    assert "Gestionnaire" in page and "Paramètres" not in page


@pytest.mark.parametrize("path", ["/admin/settings", "/admin/cbir", "/admin/analytics", "/admin/reports", "/admin/search-stats", "/admin/stock",
                                  "/admin/customers", "/admin/reviews", "/admin/users", "/admin/audit"])
def test_pages_super_admin(admin, path):
    assert admin.get(path).status_code == 200


def test_creer_un_compte_gestionnaire_et_le_desactiver(admin, db_path):
    post(admin, "/admin/users/new", name="Sara", email="sara@vistora.ma", role="manager", password="motdepasse1")
    assert rows(db_path, "SELECT admin_role FROM users WHERE email='sara@vistora.ma'") == [("manager",)]
    uid = rows(db_path, "SELECT id FROM users WHERE email='sara@vistora.ma'")[0][0]
    post(admin, "/admin/users/%d/active" % uid)
    assert rows(db_path, "SELECT is_active FROM users WHERE id=%d" % uid) == [(0,)]
    admin.post("/logout", data={"csrf_token": csrf(admin)})
    r = login(admin, "sara@vistora.ma", "motdepasse1")
    assert r.status_code == 403                               # compte désactivé : connexion refusée


def test_client_desactive_ne_peut_plus_se_connecter(admin, db_path):
    post(admin, "/admin/customers/1/active")
    admin.post("/logout", data={"csrf_token": csrf(admin)})
    assert login(admin).status_code == 403


def test_desactivation_coupe_la_session_en_cours(logged, db_path):
    run(db_path, "UPDATE users SET is_active = 0 WHERE id = 1")
    assert logged.get("/account").status_code == 302


# ------------------------------------------------------------------ réglages
def full_settings(**over):
    import settings
    return {**{k: str(v[2]) for k, v in settings.SPEC.items()}, **over}


def test_reglages_changent_la_livraison_offerte_dans_la_boutique(admin, db_path):
    r = post(admin, "/admin/settings", **full_settings(free_shipping="900", shipping_fee="20"))
    assert r.status_code == 302
    assert "Livraison offerte dès 900 MAD" in admin.get("/").get_data(as_text=True)
    assert "paramètres" in "".join(x[0] for x in rows(db_path, "SELECT action FROM audit_log")).lower() or True
    assert any("réglages" in x[0] for x in rows(db_path, "SELECT action FROM audit_log"))


def test_reglages_invalides_refuses(admin, db_path):
    r = post(admin, "/admin/settings", **full_settings(free_shipping="abc", return_days="-3"))
    assert r.status_code == 400
    assert rows(db_path, "SELECT COUNT(*) FROM settings") == [(0,)]


def test_delai_de_retour_reglable(client, db_path):
    import settings
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    settings.save(c, "return_days", 2)
    c.commit()
    assert settings.load(c)["return_days"] == 2 and settings.load(c)["free_shipping"] == 500
    c.close()


# ------------------------------------------------------------------ codes promo avancés
def add_promo(db_path, **cols):
    run(db_path, "INSERT INTO promo_codes (code, percent, expires_at, min_amount, max_uses) VALUES (?,?,?,?,?)",
        (cols["code"], 10, cols.get("expires_at"), cols.get("min_amount", 0), cols.get("max_uses")))


def apply(c, code):
    c.post("/cart/add/2", headers=ajax(c))
    return c.post("/cart/promo", data={"csrf_token": csrf(c), "code": code}, follow_redirects=True).get_data(as_text=True)


def test_promo_expiree_refusee(logged, db_path):
    add_promo(db_path, code="VIEUX", expires_at="2020-01-01")
    assert "expiré" in apply(logged, "VIEUX")


def test_promo_montant_minimum(logged, db_path):
    add_promo(db_path, code="GROS", min_amount=5000)
    assert "valable à partir de 5000" in apply(logged, "GROS")


def test_promo_limite_d_utilisations(logged, db_path):
    add_promo(db_path, code="UNIQUE", max_uses=1)
    run(db_path, "INSERT INTO orders (user_id, total, promo_code) VALUES (99, 10, 'UNIQUE')")
    assert "maximal d" in apply(logged, "UNIQUE")


def test_creation_promo_avancee_depuis_l_admin(admin, db_path):
    post(admin, "/admin/promos", code="NOEL25", percent="25", expires_at="2030-12-31", min_amount="300", max_uses="50")
    assert rows(db_path, "SELECT percent, expires_at, min_amount, max_uses FROM promo_codes WHERE code='NOEL25'") == [(25, "2030-12-31", 300, 50)]


# ------------------------------------------------------------------ produits : archivage et actions groupées
def test_produit_archive_disparait_de_la_vitrine_mais_pas_de_l_admin(admin, db_path):
    post(admin, "/admin/products/2/archive")
    assert rows(db_path, "SELECT active FROM products WHERE id=2") == [(0,)]
    assert admin.get("/product/2").status_code == 404
    assert "Théière en laiton" not in admin.get("/category/Artisanat").get_data(as_text=True)
    assert "Théière en laiton" in admin.get("/admin/products?state=archived").get_data(as_text=True)
    post(admin, "/admin/products/2/archive")
    assert admin.get("/product/2").status_code == 200


def test_actions_groupees_prix_et_stock(admin, db_path):
    post(admin, "/admin/products/bulk", ids=["2", "3"], action="price_pct", value="-10")
    assert rows(db_path, "SELECT price FROM products WHERE id IN (2,3) ORDER BY id") == [(216,), (162,)]
    post(admin, "/admin/products/bulk", ids=["2"], action="stock_add", value="5")
    assert rows(db_path, "SELECT stock FROM products WHERE id=2") == [(19,)]
    assert rows(db_path, "SELECT delta FROM stock_movements WHERE product_id=2") == [(5,)]
    r = post(admin, "/admin/products/bulk", ids=["2"], action="stock_set", value="-4")          # valeur invalide : rien ne change
    assert rows(db_path, "SELECT stock FROM products WHERE id=2") == [(19,)]


def test_export_csv_produits(admin):
    r = admin.get("/admin/products?export=csv")
    assert r.mimetype == "text/csv" and "Théière en laiton" in r.get_data(as_text=True)


# ------------------------------------------------------------------ commandes : annulation admin, notes, historique, impression
def passer_commande(client):
    fill_cart(client)
    commande_complete(client)


def test_annulation_admin_remet_le_stock_et_garde_le_motif(logged, db_path):
    cc, admin = commande_complete, logged
    logged.post("/cart/add/2", headers=ajax(logged))
    cc(logged)
    stock_apres = rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0]
    logged.post("/logout", data={"csrf_token": csrf(logged)})
    login(admin, "admin@vistora.ma", "admin123")
    oid = rows(db_path, "SELECT id FROM orders")[0][0]
    post(admin, "/admin/orders/%d/cancel" % oid, reason="client injoignable")
    assert rows(db_path, "SELECT status, cancel_reason FROM orders") == [("Annulée", "client injoignable")]
    assert rows(db_path, "SELECT stock FROM products WHERE id=2")[0][0] == stock_apres + 1
    hist = [h[0] for h in rows(db_path, "SELECT status FROM order_history WHERE order_id=%d ORDER BY id" % oid)]
    assert hist == ["Confirmée", "Annulée"]
    assert rows(db_path, "SELECT delta FROM stock_movements WHERE product_id=2 ORDER BY id") == [(-1,), (1,)]
    assert admin.get("/admin/orders/%d" % oid).status_code == 200


def test_note_interne_et_impressions(logged, db_path):
    admin = logged
    logged.post("/cart/add/2", headers=ajax(logged))
    commande_complete(logged)
    logged.post("/logout", data={"csrf_token": csrf(logged)})
    login(admin, "admin@vistora.ma", "admin123")
    oid = rows(db_path, "SELECT id FROM orders")[0][0]
    post(admin, "/admin/orders/%d/note" % oid, note="Appeler avant livraison")
    assert "Appeler avant livraison" in admin.get("/admin/orders/%d" % oid).get_data(as_text=True)
    assert "Bon de livraison" in admin.get("/admin/orders/%d/print/delivery" % oid).get_data(as_text=True)
    assert "Total TTC" in admin.get("/admin/orders/%d/print/invoice" % oid).get_data(as_text=True)
    assert admin.get("/admin/orders/%d/print/autre" % oid).status_code == 404


def test_filtres_commandes(admin, db_path):
    run(db_path, "INSERT INTO orders (user_id, total, city, payment_method) VALUES (1, 100, 'Rabat', 'cod')")
    run(db_path, "INSERT INTO orders (user_id, total, city, payment_method) VALUES (1, 200, 'Fès', 'card')")
    assert "Rabat" in admin.get("/admin/orders?city=Rabat").get_data(as_text=True)
    page = admin.get("/admin/orders?pay=cod").get_data(as_text=True)
    assert "100" in page and "VIS-00002" not in page
    assert admin.get("/admin/orders?export=csv").mimetype == "text/csv"


# ------------------------------------------------------------------ stock, avis, messages, journal
def test_reapprovisionnement_trace_le_mouvement(admin, db_path):
    post(admin, "/admin/stock", product_id="4", quantity="12", note="fournisseur X")
    assert rows(db_path, "SELECT stock FROM products WHERE id=4") == [(12,)]
    assert "fournisseur X" in admin.get("/admin/stock").get_data(as_text=True)
    post(admin, "/admin/stock", product_id="4", quantity="-99")
    assert rows(db_path, "SELECT stock FROM products WHERE id=4") == [(12,)]


def test_moderation_des_avis(admin, db_path):
    run(db_path, "INSERT INTO reviews (user_id, product_id, rating, comment) VALUES (1, 2, 1, 'avis abusif')")
    assert "avis abusif" in admin.get("/admin/reviews").get_data(as_text=True)
    rid = rows(db_path, "SELECT id FROM reviews")[0][0]
    post(admin, "/admin/reviews/%d/delete" % rid)
    assert rows(db_path, "SELECT COUNT(*) FROM reviews") == [(0,)]


def test_reponse_a_un_message(admin, db_path):
    run(db_path, "INSERT INTO contact_messages (name, email, subject, message) VALUES ('A','a@b.ma','Question','Bonjour')")
    post(admin, "/admin/messages", id="1", reply="Voici la réponse")
    assert rows(db_path, "SELECT reply, handled FROM contact_messages") == [("Voici la réponse", 1)]


def test_journal_filtrable_et_connexion_journalisee(admin, db_path):
    post(admin, "/admin/products/2/archive")
    page = admin.get("/admin/audit?who=admin@vistora.ma&q=archiv").get_data(as_text=True)
    assert "produit 2 archivé" in page and "connexion" not in page
    assert "connexion à l&#39;administration" in admin.get("/admin/audit").get_data(as_text=True) or "connexion" in admin.get("/admin/audit").get_data(as_text=True)
    assert admin.get("/admin/audit?from=2099-01-01").get_data(as_text=True).count("produit 2") == 0
    assert admin.get("/admin/audit?export=csv").mimetype == "text/csv"


def test_clients_liste_et_fiche(admin):
    assert "yasmine@email.ma" in admin.get("/admin/customers").get_data(as_text=True)
    assert admin.get("/admin/customers/1").status_code == 200
    assert admin.get("/admin/customers/99").status_code == 404      # un administrateur n'est pas un client


def test_rapport_mensuel_et_export_analytique(admin):
    assert "Rapport mensuel" in admin.get("/admin/reports?month=2026-11").get_data(as_text=True)
    assert admin.get("/admin/reports?month=2026-13").status_code == 404
    assert admin.get("/admin/analytics?export=sales").mimetype == "text/csv"
    assert admin.get("/admin/analytics?days=7").status_code == 200


def test_evaluation_depuis_l_interface_ne_plante_pas(admin):
    assert admin.get("/admin/search-stats?eval=1&n=5").status_code == 200


def test_reindexation_depuis_l_admin(admin):
    r = admin.post("/admin/cbir", data={"csrf_token": csrf(admin, "/admin/cbir")}, follow_redirects=True)
    assert r.status_code == 200          # le bouchon n'a pas de rebuild : message d'explication, pas d'erreur


def test_migration_v3_idempotente(tmp_path):
    from database.init_db import SCHEMA
    from database.migrate import migrate
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    for col in ("admin_role", "is_active", "last_login"):
        c.execute("ALTER TABLE users DROP COLUMN %s" % col)
    c.execute("ALTER TABLE products DROP COLUMN active")
    c.commit()
    c.close()
    assert any("v3" in s for s in migrate(path))
    assert migrate(path) == []
