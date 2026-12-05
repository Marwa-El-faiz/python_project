"""Tâche 5 : menu dynamique (badges, rôles), API /admin/api/badges et /admin/api/search, session passive, palette."""
import sqlite3
import time
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

import analytics
from blueprints import admin_api
from blueprints.admin_nav import NAV, build_nav, fold, search_pages
from conftest import login

ROOT = Path(__file__).resolve().parent.parent


def sql(db_path, query, params=()):
    conn = sqlite3.connect(db_path)
    conn.execute(query, params)
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


@pytest.fixture
def manager(client, db_path):
    sql(db_path, "INSERT INTO users (id, name, email, password_hash, is_admin, admin_role) VALUES (98,'Gestionnaire','gest@vistora.ma',?,1,'manager')",
        (generate_password_hash("gestion123"),))
    assert login(client, "gest@vistora.ma", "gestion123").status_code == 302
    return client


def donnees(r):
    body = r.get_json()
    assert body["ok"] is True and body["generated_at"].endswith("Z")
    assert r.headers["Cache-Control"] == "no-store"
    return body["data"]


# ---------------------------------------------------------------- compteurs
def test_badge_counts_valeurs_exactes(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    avant = analytics.badge_counts(conn, 5)
    conn.execute("INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Confirmée')")
    conn.execute("INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Confirmée')")
    conn.execute("INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Retour demandé')")
    conn.execute("INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Livrée')")
    conn.execute("INSERT INTO contact_messages (name, email, subject, message, handled) VALUES ('A','a@b.ma','S','M',0)")
    conn.execute("INSERT INTO contact_messages (name, email, subject, message, handled) VALUES ('B','b@b.ma','S','M',1)")
    conn.execute("UPDATE products SET stock = 0 WHERE id = 1")
    apres = analytics.badge_counts(conn, 5)
    assert apres["orders"] == avant["orders"] + 2 and apres["returns"] == avant["returns"] + 1
    assert apres["messages"] == avant["messages"] + 1
    assert apres["stock"] >= avant["stock"] and set(apres) == {"orders", "returns", "stock", "messages", "bad"}


def test_badge_counts_base_vide(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("DELETE FROM products")
    assert analytics.badge_counts(conn, 5) == {"orders": 0, "returns": 0, "stock": 0, "messages": 0, "bad": 0}


# ---------------------------------------------------------------- menu
def test_menu_partage_super_voit_tout_gestionnaire_non(db_path):
    super_keys = {it["label"] for _, _, items in NAV for it in items if it["super_only"]}
    groups, _ = build_nav("super", "admin.dashboard", {}, {}, lambda e, **kw: "/" + e)
    assert super_keys <= {r["label"] for g in groups for r in g["entries"]}
    groups, _ = build_nav("manager", "admin.dashboard", {}, {}, lambda e, **kw: "/" + e)
    assert not super_keys & {r["label"] for g in groups for r in g["entries"]}
    assert "systeme" not in [g["key"] for g in groups]                       # groupe vide pour ce rôle : masqué


def test_page_active_et_retours_distincts_des_commandes():
    url = lambda e, **kw: "/" + e
    groups, current = build_nav("super", "admin.orders", {"status": "Retour demandé"}, {"returns": 3}, url)
    actifs = [r["label"] for g in groups for r in g["entries"] if r["active"]]
    assert actifs == ["Retours"] and current == ("Catalogue & ventes", "Retours")
    groups, _ = build_nav("super", "admin.orders", {}, {"orders": 7}, url)
    assert [r["label"] for g in groups for r in g["entries"] if r["active"]] == ["Commandes"]
    assert [r["count"] for g in groups for r in g["entries"] if r["label"] == "Commandes"] == [7]


def test_recherche_de_pages_sans_accents_et_selon_le_role():
    assert [it["label"] for _, it in search_pages("super", "equipe")] == ["Équipe"]
    assert search_pages("manager", "equipe") == []
    assert fold("Journal d’activité") == "journal d’activite"


def test_pages_admin_rendent_menu_badges_et_groupes(admin, db_path):
    sql(db_path, "INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Confirmée')")
    html = admin.get("/admin/orders").get_data(as_text=True)
    for fragment in ('data-badge="orders"', 'data-group-toggle', 'data-palette-open', 'id="adm-palette"', 'type="module"', 'data-sidebar-collapse',
                     'aria-current="page"', 'Pilotage', 'Catalogue &amp; ventes', 'Clients &amp; contenu', 'Système'):
        assert fragment in html, fragment


def test_menu_gestionnaire_sans_entrees_reservees(manager):
    html = manager.get("/admin/").get_data(as_text=True)
    assert "Équipe" not in html and "Codes promo" not in html and "Système" not in html
    assert "Commandes" in html


# ---------------------------------------------------------------- API badges
def test_api_badges_droits(client, logged, db_path):
    assert logged.get("/admin/api/badges").status_code == 403                 # client ordinaire


def test_api_badges_visiteur_redirige(client):
    assert client.get("/admin/api/badges").status_code == 302


def test_api_badges_schema_et_cache(admin, db_path):
    d = donnees(admin.get("/admin/api/badges"))
    assert set(d) == {"orders", "returns", "stock", "messages", "bad"} and all(isinstance(v, int) for v in d.values())
    sql(db_path, "INSERT INTO orders (user_id, total, status) VALUES (1, 100, 'Confirmée')")
    assert donnees(admin.get("/admin/api/badges"))["orders"] == d["orders"]       # servi par le cache (30 s)
    admin_api._CACHE["at"] -= admin_api.TTL + 1
    assert donnees(admin.get("/admin/api/badges"))["orders"] == d["orders"] + 1   # cache expiré : valeur fraîche


def test_une_ecriture_admin_vide_le_cache(admin, db_path):
    donnees(admin.get("/admin/api/badges"))
    assert admin_api._CACHE["data"] is not None
    admin.post("/admin/messages", data={"csrf_token": __import__("conftest").csrf(admin, "/admin/messages")})
    assert admin_api._CACHE["data"] is None


def test_badges_ne_prolongent_pas_la_session_et_expirent_en_401(admin):
    ancien = time.time() - 120
    with admin.session_transaction() as s:
        s["last_seen"] = ancien
    assert admin.get("/admin/api/badges").status_code == 200
    with admin.session_transaction() as s:
        assert s["last_seen"] == ancien                                       # l'interrogation automatique n'est pas une activité
    admin.get("/admin/")
    with admin.session_transaction() as s:
        assert s["last_seen"] > ancien                                        # une vraie navigation, si
    with admin.session_transaction() as s:
        s["last_seen"] = time.time() - 24 * 3600
    r = admin.get("/admin/api/badges")
    assert r.status_code == 401 and r.get_json()["ok"] is False


# ---------------------------------------------------------------- API recherche
def test_api_search_droits(client, logged):
    assert logged.get("/admin/api/search?q=robe").status_code == 403


def test_api_search_sans_texte_renvoie_les_pages(admin):
    d = donnees(admin.get("/admin/api/search"))
    assert [g["key"] for g in d["groups"]] == ["pages"] and d["page"] == 1
    assert {"title", "subtitle", "url"} == set(d["groups"][0]["items"][0])


def test_api_search_produit_commande_client(admin, db_path):
    sql(db_path, "INSERT INTO orders (id, user_id, total, status) VALUES (12, 1, 450, 'Confirmée')")
    d = donnees(admin.get("/admin/api/search?q=Robe"))
    produits = next(g for g in d["groups"] if g["key"] == "products")
    assert produits["items"][0]["title"].startswith("Robe") and produits["items"][0]["url"].startswith("/admin/products/")
    for q in ("VIS-00012", "#12", "vis12"):
        commandes = next(g for g in donnees(admin.get("/admin/api/search?q=" + q.replace("#", "%23")))["groups"] if g["key"] == "orders")
        assert commandes["items"][0]["title"] == "VIS-00012" and "450" in commandes["items"][0]["subtitle"]
    clients = next(g for g in donnees(admin.get("/admin/api/search?q=yasmine"))["groups"] if g["key"] == "customers")
    assert clients["items"][0]["subtitle"] == "yasmine@email.ma"
    assert all(g["key"] != "customers" for g in donnees(admin.get("/admin/api/search?q=administrateur"))["groups"])   # les comptes admin n'y figurent pas


def test_api_search_pagination_et_has_more(admin):
    d = donnees(admin.get("/admin/api/search?limit=2"))
    assert len(d["groups"][0]["items"]) == 2 and d["groups"][0]["has_more"] is True
    page2 = donnees(admin.get("/admin/api/search?limit=2&page=2"))
    assert page2["groups"][0]["items"][0]["title"] != d["groups"][0]["items"][0]["title"]


@pytest.mark.parametrize("query", ["q=" + "x" * 61, "page=0", "page=abc", "limit=99", "limit=-1", "page=51"])
def test_api_search_parametres_invalides(admin, query):
    r = admin.get("/admin/api/search?" + query)
    assert r.status_code == 400 and r.get_json()["ok"] is False and r.headers["Cache-Control"] == "no-store"


def test_api_search_caracteres_speciaux_litteraux(admin):
    assert donnees(admin.get("/admin/api/search?q=%25%25"))["groups"] == []        # « %% » ne doit pas tout renvoyer
    assert donnees(admin.get("/admin/api/search?q=_____"))["groups"] == []


def test_api_search_limitation_de_debit(admin, monkeypatch):
    monkeypatch.setattr(admin_api, "SEARCH_LIMIT", 3)
    codes = [admin.get("/admin/api/search?q=robe").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]


def test_gestionnaire_ne_trouve_pas_les_pages_reservees(manager):
    titres = [it["title"] for g in donnees(manager.get("/admin/api/search?q=equipe"))["groups"] for it in g["items"]]
    assert "Équipe" not in titres


# ---------------------------------------------------------------- JS
def test_modules_js_sans_globale_ni_handler_en_ligne():
    import re
    main = (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    for module in ("theme", "sidebar", "badges", "palette"):
        assert "./%s.js" % module in main and (ROOT / ("static/js/admin/%s.js" % module)).exists()
    for f in (ROOT / "static/js/admin").glob("*.js"):
        texte = f.read_text(encoding="utf-8")
        assert not re.search(r"\bwindow\.\w+\s*=[^=]", texte), f.name           # aucune variable globale créée
        assert "innerHTML" not in texte and "eval(" not in texte, f.name        # rendu en DOM : pas de HTML injecté
    base = (ROOT / "templates/admin/base.html").read_text(encoding="utf-8")
    assert "onclick" not in base and "<script>" not in base
