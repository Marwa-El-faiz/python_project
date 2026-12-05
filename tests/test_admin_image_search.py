"""Étape 9 : page « Recherche par image » (analytics.image_search_data), GET /admin/api/image-search, exports, page rendue côté serveur."""
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import analytics
from blueprints import admin_api

ROOT = Path(__file__).resolve().parent.parent
FIN = date(2031, 1, 10)
SEUIL = {"mode": "absolute", "min_score": 0.5, "ratio": 0.8}


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


def nettoyer(c):
    c.execute("DELETE FROM visual_searches WHERE date(created_at) >= '2029-01-01'")
    c.execute("DELETE FROM search_feedback WHERE date(created_at) >= '2029-01-01'")


@pytest.fixture
def conn(db_path):
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    nettoyer(c)
    pid = pid_of(c)
    ins = """INSERT INTO visual_searches (user_id, q, ranked, created_at, duration_ms, top_score, result_count, top_category, engine, source)
             VALUES (NULL, '', ?, ?, ?, ?, ?, ?, 'baseline', ?)"""
    c.executemany(ins, [
        (json.dumps([[pid, .9]]), "2031-01-10 08:00:00", 100, .9, 1, "Mode", "upload"),
        (json.dumps([[pid, .8]]), "2031-01-10 09:00:00", 300, .8, 1, "Mode", "camera"),
        ("[]", "2031-01-09 09:00:00", 500, .3, 0, None, "upload"),
        (json.dumps([[pid, .6]]), "2031-01-02 09:00:00", 200, .6, 1, "Maison", "crop"),   # période précédente (7 j) : 4-10 janvier -> 28 déc.-3 janv.
    ])
    c.executemany("INSERT INTO search_feedback (voter, product_id, vote, query_hash, rank, score, created_at) VALUES (?,?,?,?,?,?,'2031-01-10 08:00:00')", [
        ("u1", pid, 1, "h1", 1, .9), ("u2", pid, 1, "h2", 1, .8), ("u3", pid, -1, "h3", 2, .6), ("u4", pid, 1, "h4", None, None)])
    c.commit()
    yield c
    nettoyer(c)
    c.commit()
    c.close()


def pid_of(c):
    return c.execute("SELECT id FROM products ORDER BY id LIMIT 1").fetchone()[0]


def kpi(data, key):
    return next(k for k in data["kpis"] if k["key"] == key)


# ---------------------------------------------------------------- calculs
def test_six_indicateurs_dans_l_ordre(conn):
    d = analytics.image_search_data(conn, 7, "none", end=FIN, threshold=SEUIL)
    assert [k["key"] for k in d["kpis"]] == ["searches", "empty_rate", "median_ms", "top_score", "satisfaction", "precision1"]
    assert d["compare"] is None and all(k["delta_text"] == "" and not k["has_compare"] for k in d["kpis"])


def test_valeurs_exactes(conn):
    d = analytics.image_search_data(conn, 7, "none", end=FIN, threshold=SEUIL)
    assert kpi(d, "searches")["value"] == 3 and d["totals"] == {"searches": 3, "votes": 4, "up": 3, "down": 1}
    assert kpi(d, "empty_rate")["display"] == "33,3 %"            # 1 recherche sans résultat sur 3
    assert kpi(d, "median_ms")["value"] == 300 and kpi(d, "median_ms")["display"] == "300 ms"
    assert kpi(d, "top_score")["value"] == pytest.approx(66.67, abs=0.01)   # (90 + 80 + 30) / 3
    assert kpi(d, "satisfaction")["value"] == 75                       # 3 votes positifs sur 4
    assert kpi(d, "precision1")["value"] == 100                        # 2 votes en position 1, tous positifs ; le vote sans rang est ignoré


def test_comparaison_et_ton_des_deltas(conn):
    d = analytics.image_search_data(conn, 7, "prev", end=FIN, threshold=SEUIL)
    assert d["compare"]["from"] == "2030-12-28" and d["compare"]["to"] == "2031-01-03"
    assert kpi(d, "searches")["delta_text"] == "+200,0 %" and kpi(d, "searches")["tone"] == "good"      # 3 contre 1
    assert kpi(d, "empty_rate")["has_compare"] and kpi(d, "empty_rate")["delta_text"].endswith("pt")
    assert kpi(d, "empty_rate")["tone"] == "bad"                       # 0 % -> 33,3 % : plus de recherches vides est défavorable
    assert kpi(d, "satisfaction")["delta_text"] == "n/d"               # aucun vote avant : pas de référence, pas de pourcentage inventé


def test_histogramme_et_seuil(conn):
    d = analytics.image_search_data(conn, 7, "none", end=FIN, threshold=SEUIL)
    counts = [b["count"] for b in d["scores"]["bins"]]
    assert len(counts) == 10 and sum(counts) == 3 and counts[9] == 1 and counts[8] == 1 and counts[3] == 1   # .9 -> 90-100 %, .8 -> 80-90 %, .3 -> 30-40 %
    assert d["scores"]["below_threshold"] == 1 and d["scores"]["threshold"]["value"] == 0.5
    rel = analytics.image_search_data(conn, 7, "none", end=FIN, threshold={"mode": "relative", "min_score": .5, "ratio": .8})
    assert rel["scores"]["threshold"]["value"] is None and rel["scores"]["below_threshold"] == 0


def test_score_exactement_1_reste_dans_la_derniere_tranche(conn):
    conn.execute("INSERT INTO visual_searches (q, ranked, created_at, top_score) VALUES ('', '[]', '2031-01-10 10:00:00', 1.0)")
    d = analytics.image_search_data(conn, 7, "none", end=FIN)
    assert d["scores"]["bins"][9]["count"] == 2 and d["scores"]["threshold"] is None


def test_durees_sources_categories_precision(conn):
    d = analytics.image_search_data(conn, 7, "none", end=FIN, threshold=SEUIL)
    assert d["latency"]["p50"] == 300 and d["latency"]["max"] == 500 and sum(b["count"] for b in d["latency"]["buckets"]) == 3
    assert {s["key"]: s["count"] for s in d["sources"]} == {"upload": 2, "camera": 1}
    assert [c["key"] for c in d["categories"]] == ["Mode"] and d["categories"][0]["share"] == 100
    assert [(p["rank"], p["votes"], p["value"], p["thin"]) for p in d["precision"]] == [(1, 2, 100.0, True), (2, 1, 0.0, True)]
    assert d["found"][0]["id"] == pid_of(conn) and d["found"][0]["count"] == 2


def test_anciennes_lignes_sans_mesures(conn):
    conn.execute("INSERT INTO visual_searches (q, ranked, created_at) VALUES ('', '[]', '2031-01-10 11:00:00')")           # avant la v4 : colonnes NULL
    conn.execute("INSERT INTO visual_searches (q, ranked, created_at) VALUES ('', '[[1, 0.7]]', '2031-01-10 11:30:00')")
    d = analytics.image_search_data(conn, 7, "none", end=FIN)
    assert d["totals"]["searches"] == 5
    assert d["latency"]["count"] == 3 and {s["key"] for s in d["sources"]} == {"upload", "camera"}      # source inconnue comptée comme « upload »
    assert kpi(d, "empty_rate")["value"] == 40                          # 2 vides (dont l'ancienne ligne à ranked = '[]') sur 5


def test_produits_mal_notes_periode(conn):
    assert analytics.image_search_data(conn, 7, "none", end=FIN)["bad"] == []              # 3 votes positifs, 1 négatif : pas mal noté
    conn.executemany("INSERT INTO search_feedback (voter, product_id, vote, query_hash, rank, score, created_at) VALUES (?,?,-1,?,1,.5,'2031-01-10 08:00:00')",
                     [("v1", pid_of(conn), "x1"), ("v2", pid_of(conn), "x2")])
    bad = analytics.image_search_data(conn, 7, "none", end=FIN)["bad"]                      # 3 positifs, 3 négatifs : égalité, toujours pas
    assert bad == []
    conn.execute("INSERT INTO search_feedback (voter, product_id, vote, query_hash, rank, score, created_at) VALUES ('v3', ?, -1, 'x3', 1, .5, '2031-01-10 08:00:00')", (pid_of(conn),))
    bad = analytics.image_search_data(conn, 7, "none", end=FIN)["bad"]
    assert [(b["id"], b["up"], b["down"]) for b in bad] == [(pid_of(conn), 3, 4)]


def test_periode_vide_sans_division_par_zero(conn):
    d = analytics.image_search_data(conn, 7, "year", end=date(2040, 1, 1), threshold=SEUIL)
    assert d["has_data"] is False and d["kpis"][0]["display"] == "0"
    assert [k["display"] for k in d["kpis"][1:]] == ["—"] * 5
    assert d["latency"]["p50"] is None and d["sources"] == [] and d["precision"] == [] and d["found"] == [] and sum(b["count"] for b in d["scores"]["bins"]) == 0
    json.dumps(d)


def test_courbe_continue_et_comparaison_alignee(conn):
    d = analytics.image_search_data(conn, 7, "prev", end=FIN)
    t = d["trend"]
    assert t["granularity"] == "day" and len(t["labels"]) == 7 and [s["key"] for s in t["series"]] == ["searches", "empty"]
    assert t["series"][0]["values"] == [0, 0, 0, 0, 0, 1, 2] and t["series"][1]["values"][-2] == 1
    assert len(t["compare"]["values"]) == 7 and sum(t["compare"]["values"]) == 1
    assert analytics.image_search_data(conn, 365, "none", end=FIN)["trend"]["granularity"] == "week"


def test_parametres_invalides_refuses(conn):
    for days, compare in ((14, "none"), (30, "x")):
        with pytest.raises(ValueError):
            analytics.image_search_data(conn, days, compare)


def test_percentile():
    assert analytics.percentile([], 50) is None and analytics.percentile([5], 95) == 5
    assert analytics.percentile([1, 2, 3, 4], 50) == 2.5 and analytics.percentile([0, 100], 95) == 95


# ---------------------------------------------------------------- API et page
def test_api_donnees_et_validation(admin, conn):
    r = admin.get("/admin/api/image-search?range=30&compare=prev")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    data = r.get_json()["data"]
    assert [k["key"] for k in data["kpis"]] == ["searches", "empty_rate", "median_ms", "top_score", "satisfaction", "precision1"]
    assert data["scores"]["threshold"]["mode"] in ("absolute", "relative")
    for qs in ("range=14", "range=x", "compare=zzz", "range=30;compare=none"):
        assert admin.get("/admin/api/image-search?" + qs).status_code == 400, qs


def test_api_limitee(admin):
    admin_api._HITS.clear()
    codes = [admin.get("/admin/api/image-search").status_code for _ in range(admin_api.IMAGE_SEARCH_LIMIT + 2)]
    assert codes[0] == 200 and codes[-1] == 429


def test_page_rendue_cote_serveur(admin, conn):
    html = admin.get("/admin/image-search?range=7&compare=prev").get_data(as_text=True)
    assert "data-imgsearch" in html and 'data-range="7"' in html and 'data-compare="prev"' in html
    assert html.count('data-kpi="') == 6 and 'id="imgs-data"' in html and "js/admin/main.js" in html
    assert "à </" not in html and "Période :" in html
    assert 'aria-current="page"' in html and "image_searches" in html                     # menu actif, export proposé
    assert admin.get("/admin/image-search?range=14&compare=x").status_code == 200          # valeurs invalides -> défauts
    assert 'data-range="30"' in admin.get("/admin/image-search?range=14").get_data(as_text=True)


def test_page_vide_affiche_la_note(admin, conn, monkeypatch):
    monkeypatch.setattr(analytics, "today", lambda: date(2040, 1, 1))          # aucune recherche à cette date, quelles que soient les données de la base
    html = admin.get("/admin/image-search").get_data(as_text=True)
    assert "Aucune recherche par image" in html and "data-imgs-empty hidden" not in html


def test_le_menu_pointe_vers_la_nouvelle_page(admin):
    html = admin.get("/admin/").get_data(as_text=True)
    assert 'href="/admin/image-search"' in html


# ---------------------------------------------------------------- exports
def test_export_recherches_par_jour(admin, conn):
    r = admin.get("/admin/api/export/image_searches?range=365")
    assert r.status_code == 200 and r.data.startswith(b"\xef\xbb\xbf")
    lignes = r.data.decode("utf-8-sig").splitlines()
    assert lignes[0].split(";")[:3] == ["Date", "Recherches", "Sans résultat"] and len(lignes) >= 366


def test_export_votes_par_produit(admin, conn):
    r = admin.get("/admin/api/export/image_votes?range=0")
    texte = r.data.decode("utf-8-sig")
    assert r.status_code == 200 and texte.splitlines()[0].startswith("Produit;Pertinent;Non pertinent;Satisfaction")
    assert ";3;1;75" in texte.replace(",", ".")


# ---------------------------------------------------------------- ressources statiques
def test_js_sans_html_injecte_et_charge_a_la_demande():
    js = (ROOT / "static/js/admin/imagesearch.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js
    assert "/admin/api/image-search" in (ROOT / "docs/ADMIN_API.md").read_text(encoding="utf-8")
    main = (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    assert "data-imgsearch" in main and "import('./imagesearch.js')" in main


def test_gabarit_sans_gestionnaire_en_ligne():
    html = (ROOT / "templates/admin/image_search.html").read_text(encoding="utf-8")
    assert "onclick" not in html and "onsubmit" not in html and "<script src" not in html
