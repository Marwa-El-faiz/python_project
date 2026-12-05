"""Tâche 7 : indicateurs du tableau de bord (analytics.dashboard_data), GET /admin/api/dashboard, page rendue côté serveur."""
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

import analytics
from blueprints import admin_api

ROOT = Path(__file__).resolve().parent.parent
FIN = date(2031, 1, 10)


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


def nettoyer(c):
    c.execute("DELETE FROM orders WHERE date(created_at) >= '2029-01-01'")
    c.execute("DELETE FROM users WHERE date(created_at) >= '2029-01-01'")
    c.execute("DELETE FROM visual_searches WHERE date(created_at) >= '2029-01-01'")
    c.execute("DELETE FROM search_feedback WHERE date(created_at) >= '2029-01-01'")


@pytest.fixture
def conn(db_path):
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    nettoyer(c)
    c.execute("INSERT INTO users (id, name, email, password_hash, is_admin, created_at) VALUES (9101,'Aya','aya@t.ma','x',0,'2031-01-08 10:00:00')")
    c.execute("INSERT INTO users (id, name, email, password_hash, is_admin, created_at) VALUES (9102,'Yassine','yas@t.ma','x',0,'2030-12-30 10:00:00')")
    c.executemany("INSERT INTO orders (user_id, total, status, created_at) VALUES (?, ?, ?, ?)", [
        (9101, 100, "Livrée", "2031-01-10 10:00:00"), (9102, 50, "Confirmée", "2031-01-09 09:00:00"), (9102, 70, "Annulée", "2031-01-09 11:00:00"),
        (9101, 40, "Livrée", "2030-12-31 12:00:00")])
    c.executemany("INSERT INTO visual_searches (user_id, q, ranked, created_at) VALUES (9101, 'x', '[]', ?)", [("2031-01-10 08:00:00",), ("2031-01-10 09:00:00",)])
    c.executemany("INSERT INTO search_feedback (voter, product_id, vote, query_hash, created_at) VALUES (?, 1, ?, 'h', '2031-01-10 08:00:00')", [("u9101", 1), ("u9102", 1), ("u9103", -1)])
    c.commit()
    yield c
    nettoyer(c)
    c.commit()
    c.close()


def kpi(data, key):
    return next(k for k in data["kpis"] if k["key"] == key)


# ---------------------------------------------------------------- calculs
def test_huit_indicateurs_dans_l_ordre(conn):
    d = analytics.dashboard_data(conn, 7, "none", end=FIN)
    assert [k["key"] for k in d["kpis"]] == ["revenue", "orders", "basket", "new_customers", "conversion", "cancel_rate", "searches", "satisfaction"]
    assert d["compare"] is None and all(k["delta_text"] == "" and not k["has_compare"] for k in d["kpis"])


def test_valeurs_exactes_sans_comparaison(conn):
    d = analytics.dashboard_data(conn, 7, "none", end=FIN)
    assert kpi(d, "revenue")["value"] == 150 and kpi(d, "revenue")["display"] == "150\u00a0MAD"
    assert kpi(d, "orders")["value"] == 2 and kpi(d, "basket")["value"] == 75
    assert kpi(d, "new_customers")["value"] == 1                                  # Aya (08/01) ; Yassine date du 30/12
    assert kpi(d, "cancel_rate")["display"] == "33,3\u00a0%"                      # 1 annulée sur 3 commandes
    assert kpi(d, "searches")["value"] == 2 and kpi(d, "satisfaction")["display"] == "66,7\u00a0%"
    inscrits = conn.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
    assert kpi(d, "conversion")["value"] == pytest.approx(2 / inscrits * 100, abs=0.01)   # 2 clients ont commandé / clients inscrits


def test_delta_et_ton_avec_comparaison(conn):
    d = analytics.dashboard_data(conn, 7, "prev", end=FIN)                        # précédent : 04/01 -> 10/01 ... vs 28/12 -> 03/01
    ca = kpi(d, "revenue")
    assert ca["has_compare"] and ca["compare_display"] == "40\u00a0MAD" and ca["delta_text"] == "+275,0\u00a0%" and ca["tone"] == "good"
    ann = kpi(d, "cancel_rate")
    assert ann["tone"] == "bad" and ann["delta_text"].endswith("pt")              # un taux d'annulation qui monte est défavorable
    assert kpi(d, "satisfaction")["delta_text"] == "n/d"                          # pas de votes avant : pas d'évolution inventée


def test_sparkline_trace_ou_vide(conn):
    d = analytics.dashboard_data(conn, 30, "none", end=FIN)
    assert kpi(d, "revenue")["spark"].startswith("M") and len(kpi(d, "revenue")["spark"].split("L")) <= 30
    assert analytics.dashboard_data(conn, 1, "none", end=FIN)["kpis"][0]["spark"] == ""      # un seul point : pas de tracé
    assert analytics.spark_path([None, None, 3]) == "" and analytics.spark_path([5, 5, 5]).count("L") == 2


def test_periode_vide_sans_division_par_zero(conn):
    d = analytics.dashboard_data(conn, 30, "year", end=date(2020, 1, 1))
    assert kpi(d, "basket")["value"] == 0 and kpi(d, "conversion")["display"] == "0,0\u00a0%" and kpi(d, "satisfaction")["display"] == "—"
    assert kpi(d, "revenue")["delta_text"] == "n/d"


def test_parametres_invalides_et_utilitaires(conn):
    for days, compare in ((15, "none"), (30, "demain")):
        with pytest.raises(ValueError):
            analytics.dashboard_data(conn, days, compare, end=FIN)
    now = datetime(2031, 1, 10, 12, 0, 0)
    assert analytics.relative_time("2031-01-10 11:48:00", now) == "il y a 12 min"
    assert analytics.relative_time("2031-01-10 11:59:50", now) == "à l’instant" and analytics.relative_time("2031-01-10 09:00:00", now) == "il y a 3 h"
    assert analytics.relative_time(None) == ""
    assert dict(analytics.status_counts_period(conn, "2031-01-01", "2031-01-31")) == {"Livrée": 1, "Confirmée": 1, "Annulée": 1}


# ---------------------------------------------------------------- API
def test_api_dashboard_droits(client, logged):
    assert logged.get("/admin/api/dashboard").status_code == 403


def test_api_dashboard_visiteur_redirige(client):
    assert client.get("/admin/api/dashboard").status_code in (301, 302, 401)


def test_api_dashboard_schema(admin):
    r = admin.get("/admin/api/dashboard?range=90&compare=prev")
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and r.headers["Cache-Control"] == "no-store"
    d = body["data"]
    assert {"range", "compare", "kpis", "statuses", "top", "alerts", "recent"} == set(d) and len(d["kpis"]) == 8
    assert d["range"]["days"] == 90 and d["compare"]["mode"] == "prev"
    assert all(set(k) >= {"key", "label", "display", "delta_text", "tone", "spark"} for k in d["kpis"])
    assert all(o["url"].startswith("/admin/") for o in d["recent"])


@pytest.mark.parametrize("query", ["range=15", "range=abc", "compare=demain", "range=30;DROP"])
def test_api_dashboard_parametres_invalides(admin, query):
    r = admin.get("/admin/api/dashboard?" + query)
    assert r.status_code == 400 and r.get_json()["ok"] is False


def test_api_dashboard_limitation_de_debit(admin, monkeypatch):
    monkeypatch.setattr(admin_api, "DASHBOARD_LIMIT", 2)
    assert [admin.get("/admin/api/dashboard").status_code for _ in range(3)] == [200, 200, 429]


# ---------------------------------------------------------------- page
def test_page_rendue_cote_serveur_avec_donnees(admin):
    html = admin.get("/admin/?range=7&compare=prev").get_data(as_text=True)
    assert html.count('data-kpi="') == 8 and 'id="dash-data"' in html and "Comparaison : " in html
    assert 'data-dash-set="range" data-value="7" aria-pressed="true"' in html and 'data-dash-set="compare" data-value="prev" aria-pressed="true"' in html


def test_page_periode_invalide_revient_au_defaut(admin):
    html = admin.get("/admin/?range=999&compare=zzz").get_data(as_text=True)
    assert 'data-dash-set="range" data-value="30" aria-pressed="true"' in html and "Comparaison : aucune" in html


def test_page_dashboard_gestionnaire_ok(admin):
    assert admin.get("/admin/").status_code == 200


def test_modules_dashboard_sans_globale_ni_html_injecte():
    js = (ROOT / "static/js/admin/dashboard.js").read_text(encoding="utf-8")
    trend = (ROOT / "static/js/admin/trend.js").read_text(encoding="utf-8")
    assert "./dashboard.js" in (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    assert "adm:period" in js and "adm:period" in trend and "data-trend-external" in trend
    assert "innerHTML" not in js and "eval(" not in js and "http://" not in js and "https://" not in js
