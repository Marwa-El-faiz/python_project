"""Tâche 8 : composant export_menu, GET /admin/api/export/<jeu> (CSV en flux, BOM, séparateur, journal), neutralisation des formules."""
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import analytics
import exports
from blueprints import admin_api

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def cache_vide():
    admin_api._CACHE.update(at=0.0, key=None, data=None)
    admin_api._HITS.clear()


# ---------------------------------------------------------------- CSV pur
def test_csv_bom_entetes_separateur_et_decimale():
    texte = "".join(exports.csv_stream(["Produit", "CA", "Devise"], [["Robe", 12.5, "MAD"], ["Sac", 3, "MAD"]]))
    assert texte.startswith("\ufeffProduit;CA;Devise\r\n")
    assert "Robe;12,50;MAD\r\n" in texte and "Sac;3;MAD" in texte
    virgule = "".join(exports.csv_stream(["a", "b"], [["x", 1.5]], sep=","))
    assert "x,1.50" in virgule


def test_csv_neutralise_les_formules_et_protege_le_separateur():
    texte = "".join(exports.csv_stream(["Nom"], [["=CMD()|calc"], ["+1"], ["@SUM(1)"], ["Robe; rouge"]]))
    assert "'=CMD()|calc" in texte and "'+1" in texte and "'@SUM(1)" in texte
    assert '"Robe; rouge"' in texte


def test_csv_gros_volume_en_flux():
    flux = exports.csv_stream(["n"], ([i] for i in range(12000)), batch=500)
    morceaux = list(flux)
    assert len(morceaux) > 20 and "".join(morceaux).count("\r\n") == 12001          # 1 en-tête + 12 000 lignes


def test_separateur_du_reglage():
    assert exports.separator({"export_separator": ","}) == "," and exports.separator({}) == ";"
    assert exports.separator({"export_separator": "|"}) == ";" and exports.separator(None) == ";"


def test_nom_de_fichier_date_et_explicite():
    assert exports.filename("ventes-par-jour", date(2026, 10, 29), date(2026, 11, 27), "csv") == "ventes-par-jour_2026-10-29_2026-11-27.csv"


# ---------------------------------------------------------------- API
def test_api_export_droits(client, logged):
    assert logged.get("/admin/api/export/sales").status_code == 403


def test_api_export_visiteur_redirige(client):
    assert client.get("/admin/api/export/sales").status_code in (301, 302, 401)


def test_api_export_csv_en_tetes_bom_et_lignes(admin):
    r = admin.get("/admin/api/export/sales?range=7")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv") and "charset=utf-8" in r.headers["Content-Type"]
    assert r.headers["Cache-Control"] == "no-store" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Content-Disposition"].startswith('attachment; filename="ventes-par-jour_') and r.headers["Content-Disposition"].endswith('.csv"')
    brut = r.get_data()
    assert brut.startswith("\ufeff".encode("utf-8"))
    lignes = brut.decode("utf-8-sig").split("\r\n")
    assert lignes[0] == "Date;Chiffre d’affaires;Devise;Commandes"
    assert len([l for l in lignes[1:] if l]) == 7                                    # une ligne par jour, zéros compris


def test_api_export_lignes_egales_aux_donnees_affichees(admin, db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    attendu = len(analytics.by_category(conn, analytics.since_of(90)))
    conn.close()
    lignes = [l for l in admin.get("/admin/api/export/categories?range=90").get_data(as_text=True).split("\r\n")[1:] if l]
    assert len(lignes) == attendu


def test_api_export_inscrit_au_journal(admin, db_path):
    admin.get("/admin/api/export/products?range=30")
    conn = sqlite3.connect(db_path)
    actions = [r[0] for r in conn.execute("SELECT action FROM audit_log ORDER BY id DESC LIMIT 5")]
    conn.close()
    assert any(a.startswith("Export CSV « Produits vendus » du ") for a in actions)


@pytest.mark.parametrize("query", ["range=15", "range=abc", "format=pdf", "format=csv;x", "range=-1"])
def test_api_export_parametres_invalides(admin, query):
    r = admin.get("/admin/api/export/sales?" + query)
    assert r.status_code == 400 and r.get_json()["ok"] is False


def test_api_export_jeu_inconnu(admin):
    assert admin.get("/admin/api/export/clients-prives").status_code == 404


def test_api_export_xlsx_selon_disponibilite(admin):
    r = admin.get("/admin/api/export/sales?format=xlsx&range=7")
    if exports.xlsx_available():
        assert r.status_code == 200 and r.get_data()[:2] == b"PK" and r.headers["Content-Disposition"].endswith('.xlsx"')
    else:
        assert r.status_code == 501 and "openpyxl" in r.get_json()["error"]


def test_api_export_limitation_de_debit(admin, monkeypatch):
    monkeypatch.setattr(admin_api, "EXPORT_LIMIT", 2)
    assert [admin.get("/admin/api/export/cities?range=7").status_code for _ in range(3)] == [200, 200, 429]


# ---------------------------------------------------------------- pages et JS
@pytest.mark.parametrize("page", ["/admin/", "/admin/analytics", "/admin/products", "/admin/orders", "/admin/audit", "/admin/customers"])
def test_les_pages_utilisent_le_composant_d_export(admin, page):
    html = admin.get(page).get_data(as_text=True)
    assert "data-export-toggle" in html and 'role="menu"' in html and "Exporter" in html
    assert "CSV ventes" not in html and "CSV produits" not in html


def test_analytique_sans_export_dans_les_onglets(admin):
    html = admin.get("/admin/analytics?days=30").get_data(as_text=True)
    onglets = html[html.index('role="tablist"'):html.index('data-an-pane')]
    assert "export" not in onglets.lower() and "data-export-url=" in html and "Période : 30 derniers jours" in html


def test_ancien_export_toujours_disponible(admin):
    r = admin.get("/admin/analytics?days=30&export=sales")
    assert r.status_code == 200 and "csv" in r.headers["Content-Type"]


def test_modules_export_et_toast_sans_globale_ni_html():
    for nom in ("export", "ui"):
        texte = (ROOT / ("static/js/admin/%s.js" % nom)).read_text(encoding="utf-8")
        assert "innerHTML" not in texte and "eval(" not in texte and "alert(" not in texte
    main = (ROOT / "static/js/admin/main.js").read_text(encoding="utf-8")
    assert "./export.js" in main and "initExports()" in main
    assert "role=\"menu\"" in (ROOT / "templates/admin/_ui.html").read_text(encoding="utf-8")
