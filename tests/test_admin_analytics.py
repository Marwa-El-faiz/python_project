"""Tâche 10 : page Analytique (5 onglets) - analytics_deep (valeurs exactes sur un jeu connu) et GET /admin/api/analytics/<section>."""
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import analytics_deep as D
from blueprints import admin_api
from database import init_db

ROOT = Path(__file__).resolve().parent.parent
FIN = date(2031, 1, 31)


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


def schema(tmp_path, name="a.db"):
    c = sqlite3.connect(tmp_path / name)
    c.row_factory = sqlite3.Row
    c.executescript(init_db.SCHEMA)
    c.executescript(init_db.SCHEMA_V2)
    return c


def add_order(c, oid, uid, when, items, status="Livrée", shipping=0, discount=0, delivery="standard", city="Casablanca", pay="card", promo=None, delivered=None, reason=None):
    subtotal = sum(q * p for _, q, p in items)
    c.execute("""INSERT INTO orders (id, user_id, total, shipping, discount, status, delivery, promo_code, city, payment_method, created_at, delivered_at, cancel_reason)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (oid, uid, subtotal - discount + shipping, shipping, discount, status, delivery, promo, city, pay, when, delivered, reason))
    for pid, q, p in items:
        c.execute("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?,?,?,?)", (oid, pid, q, p))


@pytest.fixture
def conn(tmp_path):
    c = schema(tmp_path)
    for uid, name, admin, created in ((1, "Admin", 1, "2030-01-01 00:00:00"), (2, "Aya", 0, "2030-12-10 10:00:00"), (3, "Omar", 0, "2030-12-20 10:00:00"),
                                      (4, "Salma", 0, "2031-01-05 10:00:00"), (5, "Karim", 0, "2031-01-25 10:00:00")):
        c.execute("INSERT INTO users (id, name, email, password_hash, is_admin, created_at) VALUES (?,?,?,?,?,?)", (uid, name, name.lower() + "@t.ma", "x", admin, created))
    for pid, name, cat, price, stock in ((1, "Robe", "Mode", 100, 5), (2, "Sac", "Mode", 200, 3), (3, "Lampe", "Maison", 300, 0), (4, "Vase", "Maison", 50, 9)):
        c.execute("INSERT INTO products (id, name, category, price, image_path, stock, active) VALUES (?,?,?,?,?,?,1)", (pid, name, cat, price, "dataset/x.jpg", stock))
    add_order(c, 1, 2, "2031-01-10 10:00:00", [(1, 2, 100)], shipping=30, delivered="2031-01-13 10:00:00")
    add_order(c, 2, 3, "2031-01-12 14:00:00", [(2, 1, 200), (3, 1, 300)], discount=50, promo="PROMO10", city="Rabat", pay="cod", delivered="2031-01-20 14:00:00")
    add_order(c, 3, 2, "2031-01-20 20:00:00", [(1, 1, 100)], status="Expédiée", shipping=60, delivery="express")
    add_order(c, 4, 4, "2031-01-25 09:00:00", [(3, 1, 300)], status="Annulée", reason="Erreur")
    add_order(c, 5, 5, "2031-01-30 12:00:00", [(1, 1, 100)], status="Confirmée", shipping=30)
    add_order(c, 6, 3, "2031-01-15 08:00:00", [(2, 1, 200)], status="Confirmée", shipping=30, city="Fès", pay="cod")
    for status, when in (("Confirmée", "2031-01-10 10:00:00"), ("Préparée", "2031-01-10 22:00:00"), ("Expédiée", "2031-01-11 16:00:00"), ("Livrée", "2031-01-13 10:00:00")):
        c.execute("INSERT INTO order_history (order_id, status, by_who, created_at) VALUES (1, ?, 'admin', ?)", (status, when))
    c.commit()
    yield c
    c.close()


# ---------------------------------------------------------------- briques pures
def test_moyenne_mobile():
    assert D.moving_average([10, 20, 30, 40], 2) == [10, 15, 25, 35] and D.moving_average([None, 4], 2) == [None, 4]


def test_pics_et_creux():
    labels = ["j%d" % i for i in range(7)]
    found = D.detect_peaks(labels, [10, 10, 10, 10, 30, 10, 2])
    assert [(f["index"], f["kind"]) for f in found] == [(4, "peak"), (6, "dip")]
    assert found[0]["pct"] == 200.0 and found[0]["text"].startswith("+200 %") and found[1]["pct"] < -80
    assert D.detect_peaks(labels[:3], [10, 50, 1]) == []                         # historique insuffisant
    assert D.detect_peaks(labels, [0] * 7) == []                                  # moyenne nulle : pas de division par zéro


def test_scores_rfm_et_segments():
    assert [D.recency_score(d) for d in (0, 14, 15, 30, 60, 120, 121)] == [5, 5, 4, 4, 3, 2, 1]
    assert [D.frequency_score(n) for n in (1, 2, 3, 5, 6)] == [1, 2, 3, 4, 5]
    assert [D.rfm_segment(*rf) for rf in ((5, 5), (3, 3), (5, 1), (1, 4), (1, 1), (3, 1))] == ["Champions", "Fidèles", "Prometteurs", "À risque", "Dormants", "Autres"]


def test_pareto_classes_abc():
    rows = [{"name": n, "revenue": r} for n, r in (("a", 80), ("b", 10), ("c", 5), ("d", 5))]
    p = D.pareto(rows)
    assert [c["products"] for c in p["classes"]] == [1, 2, 1] and [c["share"] for c in p["classes"]] == [80.0, 15.0, 5.0]
    assert p["points"][-1]["cumulative"] == 100.0 and D.pareto([])["available"] is False


# ---------------------------------------------------------------- sections sur le jeu connu
def test_ventes_tendance_cascade_et_carte_de_chaleur(conn):
    d = D.section_data(conn, "sales-detail", 30, "none", "day", end=FIN)
    assert d["trend"]["totals"] == {"revenue": 1200.0, "orders": 5, "basket": 240.0}
    steps = {s["key"]: s["value"] for s in d["waterfall"]["steps"]}
    assert steps == {"gross": 1100.0, "discount": -50.0, "shipping": 150.0, "net": 1200.0} and steps["gross"] + steps["discount"] + steps["shipping"] == steps["net"]
    hm = d["heatmap"]
    assert sum(map(sum, hm["grid"])) == 5 and hm["grid"][date(2031, 1, 10).weekday()][10] == 1 and hm["weekdays"][0] == "Lundi"
    assert len(d["moving_average"]) == 30


def test_prevision_indisponible_sans_historique(conn):
    f = D.section_data(conn, "sales-detail", 30, "none", "day", end=FIN)["forecast"]
    assert f["available"] is False and "Historique insuffisant" in f["reason"]


def test_prevision_sur_ventes_regulieres(tmp_path):
    c = schema(tmp_path, "f.db")
    c.execute("INSERT INTO users (id, name, email, password_hash, is_admin, created_at) VALUES (2,'A','a@t.ma','x',0,'2031-02-01 00:00:00')")
    for i in range(40):
        add_order(c, i + 1, 2, "2031-03-%02d 12:00:00" % (i + 1) if i < 31 else "2031-04-%02d 12:00:00" % (i - 30), [(1, 1, 100)])
    f = D.forecast(c, date(2031, 4, 9))
    assert f["available"] and f["horizon"] == 30 and len(f["values"]) == 30 and f["history_days"] == 40
    assert all(abs(v - 100) < 1 for v in f["values"]) and abs(f["total"] - 3000) < 30
    assert all(lo <= v <= hi for lo, v, hi in zip(f["low"], f["values"], f["high"])) and "Estimation" in f["method"]
    c.close()


def test_produits(conn):
    d = D.section_data(conn, "products", 30, "none", "day", end=FIN)
    assert [p["name"] for p in d["top"]] == ["Robe", "Sac", "Lampe"] and d["top"][0]["revenue"] == 400.0 and d["sold_products"] == 3
    assert d["flop"][0]["name"] == "Lampe" and d["pareto"]["classes"][0]["products"] == 3
    assert d["unsold"]["count"] == 1 and d["unsold"]["items"][0]["name"] == "Vase"
    assert {c["label"]: c["revenue"] for c in d["categories"]} == {"Mode": 800.0, "Maison": 300.0} and d["categories"][0]["share"] == 72.7
    assert d["promos"] == [{"code": "PROMO10", "uses": 1, "revenue": 450.0, "discount": 50.0}]
    assert {m["name"] for m in d["risers"]} == {"Robe", "Sac", "Lampe"} and d["fallers"] == []


def test_produits_filtre_categorie(conn):
    d = D.section_data(conn, "products", 30, "none", "day", category="Maison", end=FIN)
    assert [p["name"] for p in d["top"]] == ["Lampe"] and d["sold_products"] == 1 and d["unsold"]["items"][0]["name"] == "Vase"
    assert len(d["categories"]) == 2                                                 # le tableau par catégorie n'est jamais filtré
    with pytest.raises(ValueError):
        D.section_data(conn, "products", 30, "none", "day", category="Inconnue", end=FIN)


def test_clients(conn):
    d = D.section_data(conn, "clients", 30, "none", "day", end=FIN)
    kp = {k["key"]: k["display"] for k in d["kpis"]}
    assert kp["active"] == "3" and kp["signups"] == "2" and kp["repurchase"] == "66,7\u00a0%" and kp["clv"] == "400\u00a0MAD"
    nr = d["new_vs_returning"]
    assert sum(nr["new"]) == 3 and sum(nr["returning"]) == 2 and nr["returning"][nr["labels"].index("2031-01-20")] == 1
    assert {s["label"]: s["customers"] for s in d["rfm"]["segments"]}["Prometteurs"] == 3 and sum(map(sum, d["rfm"]["matrix"])) == 3
    rows = {r["cohort"]: r for r in d["cohorts"]["rows"]}
    assert rows["2030-12"]["size"] == 2 and rows["2030-12"]["cells"][:2] == [0.0, 100.0]
    assert rows["2031-01"]["cells"][0] == 50.0 and rows["2031-01"]["cells"][1] is None and len(d["cohorts"]["rows"]) == 12
    assert d["top_customers"][0]["name"] == "Omar" and d["top_customers"][0]["revenue"] == 680.0
    assert sum(D.section_data(conn, "clients", 30, "none", "month", end=FIN)["new_vs_returning"]["new"]) == 3


def test_geographie_et_paiements(conn):
    d = D.section_data(conn, "geo", 30, "none", "day", end=FIN)
    assert [(c["label"], c["revenue"]) for c in d["cities"]] == [("Casablanca", 520.0), ("Rabat", 450.0), ("Fès", 230.0)]
    assert {p["key"]: p["share"] for p in d["payments"]} == {"card": 60.0, "cod": 40.0}
    std = next(x for x in d["delivery"] if x["key"] == "standard")
    assert std["orders"] == 4 and std["avg_delay_days"] == 5.5 and next(x for x in d["delivery"] if x["key"] == "express")["avg_delay_days"] is None


def test_operations(conn):
    d = D.section_data(conn, "ops", 30, "none", "day", end=FIN)
    assert [(s["hours"], s["n"]) for s in d["lifecycle"]["steps"]] == [(12.0, 1), (18.0, 1), (42.0, 1)]
    assert d["delivery_time"]["counts"][2] == 1 and d["delivery_time"]["counts"][6] == 1 and d["delivery_time"]["n"] == 2
    assert d["on_time"]["rate"] == 50.0 and d["on_time"]["delivered"] == 2
    # commande 6 : « Confirmée » depuis 16 jours (> 3) ; commande 3 : « Expédiée » depuis 11 jours (> 7) ; commande 5 (1 jour) n'est pas bloquée
    assert d["blocked"]["count"] == 2 and [(b["ref"], b["age_days"]) for b in d["blocked"]["items"]] == [("VIS-00006", 16), ("VIS-00003", 11)]
    c = d["cancellations"]
    assert c["cancelled"] == 1 and c["total"] == 6 and c["reasons"] == [{"reason": "Erreur", "n": 1}] and c["rate"][c["labels"].index("2031-01-25")] == 100.0


def test_periode_vide_sans_division_par_zero(conn):
    for section in D.SECTIONS:
        D.section_data(conn, section, 7, "prev", "week", end=date(2020, 1, 1))     # ne doit rien lever
    assert D.section_data(conn, "clients", 7, "none", "day", end=date(2020, 1, 1))["kpis"][2]["display"] == "—"


def test_parametres_invalides(conn):
    for kw in (dict(days=15), dict(compare="x"), dict(granularity="h"), dict(section="nope")):
        args = dict(section="geo", days=30, compare="none", granularity="day")
        args.update(kw)
        with pytest.raises(ValueError):
            D.section_data(conn, **args)


# ---------------------------------------------------------------- API et page
@pytest.mark.parametrize("section", D.SECTIONS)
def test_api_sections_schema(admin, section):
    r = admin.get("/admin/api/analytics/%s?range=90&compare=prev&granularity=week" % section)
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and r.headers["Cache-Control"] == "no-store" and isinstance(body["data"], dict) and body["data"]


def test_api_ventes_detail_contenu(admin):
    d = admin.get("/admin/api/analytics/sales-detail?range=30").get_json()["data"]
    assert {"trend", "moving_average", "peaks", "waterfall", "forecast", "heatmap"} == set(d)


def test_api_section_legere_inchangee(admin):
    assert set(admin.get("/admin/api/analytics/sales").get_json()["data"]) == {"trend"}


@pytest.mark.parametrize("query", ["range=15", "compare=x", "granularity=h", "category=Inconnue-xyz"])
def test_api_parametres_invalides(admin, query):
    r = admin.get("/admin/api/analytics/products?" + query)
    assert r.status_code == 400 and r.get_json()["ok"] is False


def test_api_droits_client_refuse(client, logged):
    assert logged.get("/admin/api/analytics/clients").status_code == 403


def test_api_visiteur_redirige(client):
    assert client.get("/admin/api/analytics/clients").status_code in (301, 302, 401)


def test_api_section_inconnue(admin):
    assert admin.get("/admin/api/analytics/inconnue").status_code == 404


def test_api_limitation_de_debit(admin, monkeypatch):
    monkeypatch.setattr(admin_api, "ANALYTICS_LIMIT", 2)
    assert [admin.get("/admin/api/analytics/geo").status_code for _ in range(3)] == [200, 200, 429]


def test_page_analytique_onglets_et_filtres(admin):
    html = admin.get("/admin/analytics?range=90&tab=clients&category=Mode").get_data(as_text=True)
    assert html.count('role="tab"') == 5 and 'data-tab="clients"' in html and 'data-range="90"' in html and 'role="tabpanel"' in html
    assert "data-an-category" in html and "data-export-toggle" in html and "Voir en tableau" in html


def test_ancien_export_toujours_disponible(admin):
    r = admin.get("/admin/analytics?days=30&export=sales")
    assert r.status_code == 200 and "csv" in r.headers["Content-Type"]


def test_module_analytics_js_sans_html_injecte():
    js = (ROOT / "static/js/admin/analytics.js").read_text(encoding="utf-8")
    assert "./analytics.js" in (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "eval(" not in js and "https://" not in js and "http://" not in js
