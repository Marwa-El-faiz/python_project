"""Tâche 6 : Chart.js local, courbe du chiffre d'affaires (analytics.sales_trend) et GET /admin/api/analytics/sales."""
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import analytics
from blueprints import admin_api

ROOT = Path(__file__).resolve().parent.parent
FIN = date(2031, 1, 10)            # dates lointaines : aucune commande de la base de test ne s'y trouve


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


@pytest.fixture
def conn(db_path):
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    c.execute("DELETE FROM orders WHERE date(created_at) >= '2029-01-01'")
    commandes = [(100, "Livrée", "2031-01-10 10:00:00"), (50, "Confirmée", "2031-01-09 09:00:00"), (70, "Annulée", "2031-01-09 11:00:00"),
                 (25, "Retournée", "2031-01-08 08:00:00"), (30, "Livrée", "2031-01-03 12:00:00"), (200, "Livrée", "2030-12-31 12:00:00"),
                 (40, "Livrée", "2030-12-20 12:00:00")]
    c.executemany("INSERT INTO orders (user_id, total, status, created_at) VALUES (1, ?, ?, ?)", commandes)
    c.commit()
    yield c
    c.execute("DELETE FROM orders WHERE date(created_at) >= '2029-01-01'")
    c.commit()
    c.close()


# ---------------------------------------------------------------- calculs purs
def test_courbe_jour_valeurs_exactes(conn):
    t = analytics.sales_trend(conn, 7, "day", "none", end=FIN)
    assert t["labels"][0] == "2031-01-04" and t["labels"][-1] == "2031-01-10" and len(t["labels"]) == 7
    assert t["series"][0]["values"] == [0, 0, 0, 0, 0, 50.0, 100.0]           # annulée et retournée exclues
    assert t["series"][1]["values"] == [0, 0, 0, 0, 0, 1, 1]
    assert t["totals"] == {"revenue": 150.0, "orders": 2, "basket": 75.0}
    assert t["compare"] is None and t["compare_series"] is None


def test_comparaison_periode_precedente(conn):
    t = analytics.sales_trend(conn, 7, "day", "prev", end=FIN)
    assert t["compare"] == {"mode": "prev", "from": "2030-12-28", "to": "2031-01-03"}
    assert t["compare_series"][0]["values"] == [0, 0, 0, 200.0, 0, 0, 30.0]       # 31/12 et 03/01
    assert t["compare_series"][0]["labels"][0] == "2030-12-28" and len(t["compare_series"][0]["labels"]) == 7
    assert t["totals"]["compare_revenue"] == 230.0 and t["totals"]["delta_revenue_pct"] == pytest.approx(-80 / 230 * 100)


def test_comparaison_annee_precedente_sans_donnees(conn):
    t = analytics.sales_trend(conn, 7, "day", "year", end=FIN)
    assert t["compare"]["from"] == "2030-01-04" and t["totals"]["compare_revenue"] == 0
    assert t["totals"]["delta_revenue_pct"] is None                         # division par zéro évitée


def test_regroupement_semaine_et_mois(conn):
    mois = analytics.sales_trend(conn, 30, "month", "none", end=FIN)
    assert mois["labels"] == ["2030-12-12", "2031-01-01"]                  # seau partiel ramené au début de la période
    assert mois["series"][0]["values"] == [240.0, 180.0] and mois["series"][1]["values"] == [2, 3]
    semaines = analytics.sales_trend(conn, 30, "week", "none", end=FIN)
    assert all(date.fromisoformat(d).weekday() == 0 for d in semaines["labels"][1:])   # les seaux suivants commencent un lundi
    assert sum(semaines["series"][0]["values"]) == mois["totals"]["revenue"] == 420.0


def test_periode_vide_et_parametres_invalides(conn):
    t = analytics.sales_trend(conn, 7, "day", "prev", end=date(2020, 1, 1))
    assert t["totals"]["orders"] == 0 and t["totals"]["basket"] == 0 and set(t["series"][0]["values"]) == {0}
    for args in ((0, "day", "none"), (7, "hour", "none"), (7, "day", "demain")):
        with pytest.raises(ValueError):
            analytics.sales_trend(conn, *args, end=FIN)


def test_delta_pct_et_fenetres():
    assert analytics.delta_pct(150, 100) == 50 and analytics.delta_pct(5, 0) is None and analytics.delta_pct(0, 0) is None
    assert analytics.compare_window(date(2028, 2, 29), date(2028, 3, 6), "year") == (date(2027, 2, 28), date(2027, 3, 6))
    assert analytics.compare_window(date(2031, 1, 4), date(2031, 1, 10), "none") is None


# ---------------------------------------------------------------- API
def test_api_courbe_droits(client, logged):
    assert logged.get("/admin/api/analytics/sales").status_code == 403


def test_api_courbe_visiteur_redirige(client):
    assert client.get("/admin/api/analytics/sales").status_code in (301, 302, 401)


def test_api_courbe_schema(admin):
    r = admin.get("/admin/api/analytics/sales?range=90&compare=prev&granularity=week")
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and r.headers["Cache-Control"] == "no-store"
    t = body["data"]["trend"]
    assert {"granularity", "range", "labels", "series", "compare", "compare_series", "totals"} == set(t)
    assert [s["key"] for s in t["series"]] == ["revenue", "orders"] and all(len(s["values"]) == len(t["labels"]) for s in t["series"])
    assert t["range"]["days"] == 90 and t["compare"]["mode"] == "prev"


def test_api_courbe_valeurs_par_defaut(admin):
    t = admin.get("/admin/api/analytics/sales").get_json()["data"]["trend"]
    assert t["range"]["days"] == 30 and t["granularity"] == "day" and t["compare"] is None


@pytest.mark.parametrize("query", ["range=15", "range=abc", "range=-7", "compare=demain", "granularity=heure", "range=30;DROP"])
def test_api_courbe_parametres_invalides(admin, query):
    r = admin.get("/admin/api/analytics/sales?" + query)
    assert r.status_code == 400 and r.get_json()["ok"] is False and r.headers["Cache-Control"] == "no-store"


def test_api_courbe_section_inconnue(admin):
    r = admin.get("/admin/api/analytics/inconnue")
    assert r.status_code == 404 and r.get_json()["ok"] is False


def test_api_courbe_limitation_de_debit(admin, monkeypatch):
    monkeypatch.setattr(admin_api, "ANALYTICS_LIMIT", 2)
    codes = [admin.get("/admin/api/analytics/sales").status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


# ---------------------------------------------------------------- page et ressources locales
def test_page_tableau_de_bord_contient_la_courbe(admin):
    html = admin.get("/admin/").get_data(as_text=True)
    assert "data-trend=" in html and "/admin/api/analytics/sales" in html and "Voir en tableau" in html
    assert "cdn" not in html.lower().replace("cdnjs", "")                   # aucune ressource externe


def test_chartjs_local_versionne_avec_licence():
    dossier = ROOT / "static/vendor/chartjs"
    assert (dossier / "chart-4.4.7.esm.js").stat().st_size > 50_000
    assert "MIT" in (dossier / "LICENSE.md").read_text(encoding="utf-8")


def test_modules_courbe_sans_globale_ni_html_injecte():
    charts = (ROOT / "static/js/admin/charts.js").read_text(encoding="utf-8")
    trend = (ROOT / "static/js/admin/trend.js").read_text(encoding="utf-8")
    assert "../../vendor/chartjs/chart-4.4.7.esm.js" in charts and "./charts.js" in trend
    assert "./trend.js" in (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    for texte in (charts, trend):
        assert "innerHTML" not in texte and "eval(" not in texte and "http://" not in texte and "https://" not in texte
