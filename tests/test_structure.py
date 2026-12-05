"""A6 / B13 : le découpage en modules ne change ni les URL ni les endpoints ; la livraison offerte vient de la config."""
import core
from conftest import csrf, login

URLS = {  # (règle, méthodes) : la liste complète des routes de l'application avant le découpage
    ("/", "GET"), ("/dataset/<path:filename>", "GET"), ("/category/<slug>", "GET"), ("/product/<int:pid>", "GET"),
    ("/product/<int:pid>/review", "POST"), ("/favorite/<int:pid>", "POST"), ("/favorites", "GET"),
    ("/search", "GET"), ("/search", "POST"), ("/cart", "GET"), ("/cart/add/<int:pid>", "POST"),
    ("/cart/update/<int:item_id>", "POST"), ("/cart/remove/<int:item_id>", "POST"), ("/cart/promo", "POST"),
    ("/register", "GET"), ("/register", "POST"), ("/login", "GET"), ("/login", "POST"), ("/logout", "POST"),
    ("/account", "GET"), ("/static/<path:filename>", "GET"),
}


NEW_URLS = {  # ajoutées en phase 3 (B4) : tunnel de commande, commandes, pages statiques
    ("/checkout", "GET"), ("/checkout/address", "GET"), ("/checkout/address", "POST"), ("/checkout/delivery", "GET"),
    ("/checkout/delivery", "POST"), ("/checkout/payment", "GET"), ("/checkout/payment", "POST"), ("/orders", "GET"),
    ("/orders/<int:oid>", "GET"), ("/orders/<int:oid>/confirmation", "GET"),
    ("/aide", "GET"), ("/livraison", "GET"), ("/conditions", "GET"),
}


ADMIN_URLS = {  # ajoutées en phase 5 : espace administrateur
    ("/admin/", "GET"), ("/admin/products", "GET"), ("/admin/products/new", "GET"), ("/admin/products/new", "POST"),
    ("/admin/products/<int:pid>/edit", "GET"), ("/admin/products/<int:pid>/edit", "POST"),
    ("/admin/products/<int:pid>/delete", "POST"), ("/admin/orders", "GET"), ("/admin/orders/<int:oid>", "GET"),
    ("/admin/orders/<int:oid>/status", "POST"), ("/admin/promos", "GET"), ("/admin/promos", "POST"),
    ("/admin/promos/<code>/toggle", "POST"), ("/admin/promos/<code>/delete", "POST"),
}


V3_URLS = {  # v3 : espace professionnel (analytique, stock, clients, avis, réglages, moteur CBIR, impressions, actions groupées)
    ('/admin/analytics', 'GET'),
    ('/admin/cbir', 'GET'),
    ('/admin/cbir', 'POST'),
    ('/admin/customers', 'GET'),
    ('/admin/customers/<int:uid>', 'GET'),
    ('/admin/customers/<int:uid>/active', 'POST'),
    ('/admin/orders/<int:oid>/cancel', 'POST'),
    ('/admin/orders/<int:oid>/note', 'POST'),
    ('/admin/orders/<int:oid>/print/<doc>', 'GET'),
    ('/admin/products/<int:pid>/archive', 'POST'),
    ('/admin/products/bulk', 'POST'),
    ('/admin/reports', 'GET'),
    ('/admin/reviews', 'GET'),
    ('/admin/reviews/<int:rid>/delete', 'POST'),
    ('/admin/search-stats', 'GET'),
    ('/admin/settings', 'GET'),
    ('/admin/settings', 'POST'),
    ('/admin/stock', 'GET'),
    ('/admin/stock', 'POST'),
    ('/admin/users/<int:uid>/active', 'POST'),
    ('/admin/users/new', 'POST'),
}


V2_URLS = {  # ajoutées en v2 : retours, profil, adresses, comparateur, suggestions, pages légales, SEO, admin étendu
    ('/account/addresses', 'GET'),
    ('/account/addresses', 'POST'),
    ('/account/addresses/<int:aid>/<action>', 'POST'),
    ('/account/profile', 'GET'),
    ('/account/profile', 'POST'),
    ('/admin/audit', 'GET'),
    ('/admin/feedback', 'GET'),
    ('/admin/messages', 'GET'),
    ('/admin/messages', 'POST'),
    ('/admin/orders/<int:oid>/return', 'POST'),
    ('/admin/users', 'GET'),
    ('/admin/users/<int:uid>/role', 'POST'),
    ('/brand/<path:name>', 'GET'),
    ('/compare', 'GET'),
    ('/compare/clear', 'POST'),
    ('/compare/toggle/<int:pid>', 'POST'),
    ('/confidentialite', 'GET'),
    ('/contact', 'GET'),
    ('/contact', 'POST'),
    ('/forgot', 'GET'),
    ('/forgot', 'POST'),
    ('/mentions-legales', 'GET'),
    ('/orders/<int:oid>/cancel', 'POST'),
    ('/orders/<int:oid>/invoice', 'GET'),
    ('/orders/<int:oid>/return', 'POST'),
    ('/product/<int:pid>/alert', 'POST'),
    ('/reset/<token>', 'GET'),
    ('/reset/<token>', 'POST'),
    ('/retours', 'GET'),
    ('/review/<int:rid>/helpful', 'POST'),
    ('/robots.txt', 'GET'),
    ('/search/feedback', 'POST'),
    ('/search/history', 'GET'),
    ('/search/history/<int:hid>', 'GET'),
    ('/sitemap.xml', 'GET'),
    ('/suggest', 'GET'),
}


V4_URLS = {  # refonte admin : API JSON (menu, tableau de bord, analytique, exports), page Recherche par image
    ('/admin/api/analytics/<section>', 'GET'),
    ('/admin/api/badges', 'GET'),
    ('/admin/api/dashboard', 'GET'),
    ('/admin/api/export/<dataset>', 'GET'),
    ('/admin/api/image-search', 'GET'),
    ('/admin/api/search', 'GET'),
    ('/admin/image-search', 'GET'),
}


def test_A6_toutes_les_urls_sont_conservees(client):
    rules = {(r.rule, m) for r in client.application.url_map.iter_rules() for m in r.methods - {"HEAD", "OPTIONS"}}
    assert URLS <= rules                      # aucune URL d'origine n'a disparu
    assert rules == URLS | NEW_URLS | ADMIN_URLS | V2_URLS | V3_URLS | V4_URLS           # et rien d'autre n'a été ajouté sans être listé ici


def test_A6_blueprints_enregistres(client):
    assert set(client.application.blueprints) == {"catalog", "search", "cart", "orders", "pages", "auth", "admin"}


def test_A6_app_py_ne_garde_que_la_creation():
    import app
    source = open(app.__file__, encoding="utf-8").read()
    assert "@app.route" not in source and len(source.splitlines()) < 60


def set_setting(db_path, key, value):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()


def test_B13_seuil_de_livraison_offerte_vient_des_reglages(client, db_path):
    assert "Livraison offerte dès 500 MAD" in client.get("/").get_data(as_text=True)
    set_setting(db_path, "free_shipping", 700)       # v3 : réglage modifiable dans l'administration
    assert "Livraison offerte dès 700 MAD" in client.get("/").get_data(as_text=True)


def test_B13_la_page_panier_utilise_le_meme_reglage(client, db_path):
    login(client)
    client.post("/cart/add/2", data={"csrf_token": csrf(client)})         # panier non vide : la barre de progression s'affiche
    set_setting(db_path, "free_shipping", 700)
    assert "/ 700 MAD" in client.get("/cart").get_data(as_text=True)


def test_A9_rechargeur_coupe_avec_le_vrai_moteur():
    from types import SimpleNamespace
    from app import reloader_enabled
    assert reloader_enabled(True, SimpleNamespace(IS_STUB=True)) is True       # bouchon : rechargement utile
    assert reloader_enabled(True, SimpleNamespace(IS_STUB=False)) is False     # vrai moteur : un seul chargement du modèle
    assert reloader_enabled(True, SimpleNamespace()) is False                  # moteur de Meriem sans IS_STUB : prudence
    assert reloader_enabled(False, SimpleNamespace(IS_STUB=True)) is False     # pas de debug, pas de rechargeur
