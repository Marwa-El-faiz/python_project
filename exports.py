"""Jeux de données exportables de l'administration (CSV en flux, XLSX facultatif), sans Flask.

CSV : UTF-8 avec BOM (ouverture correcte dans Excel), séparateur configurable (« ; » par défaut), en-têtes en français, montants sans symbole
monétaire (colonne « Devise »), décimale « , » avec « ; ». Les cellules texte qui commencent par = + - @ sont neutralisées (injection de formules).
XLSX : seulement si le paquet openpyxl est installé (voir xlsx_available) ; le CSV fonctionne sans.
"""
import csv
import io
from datetime import timedelta

import analytics

CURRENCY = "MAD"
SEPARATORS = (";", ",", "\t")
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
BIG = 10 ** 6


def separator(conf):
    """Séparateur CSV du réglage « export_separator » (défaut « ; »)."""
    try:
        value = conf.get("export_separator", ";")
    except (AttributeError, TypeError):
        value = ";"
    return value if value in SEPARATORS else ";"


def safe_text(value):
    return "'" + value if isinstance(value, str) and value.startswith(FORMULA_START) else value


def cell(value, sep=";"):
    if value is None:
        return ""
    if isinstance(value, float):
        txt = "%.2f" % value
        return txt.replace(".", ",") if sep == ";" else txt
    return safe_text(value) if isinstance(value, str) else value


def csv_stream(headers, rows, sep=";", batch=500):
    """Génère le CSV par paquets de `batch` lignes (jamais tout en mémoire) : BOM, puis en-têtes, puis lignes."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=sep, lineterminator="\r\n")
    writer.writerow(headers)
    yield "\ufeff"
    for n, row in enumerate(rows, 1):
        writer.writerow([cell(v, sep) for v in row])
        if n % batch == 0:
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
    yield buf.getvalue()


def xlsx_available():
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def xlsx_bytes(headers, rows, title):
    from openpyxl import Workbook
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title[:31])
    ws.append(list(headers))
    for row in rows:
        ws.append([safe_text(v) for v in row])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ----------------------------------------------------------------------------- jeux de données
def period_of(conn, days):
    """(début, fin) ISO de la période exportée ; 0 = depuis la première commande."""
    end = analytics.today()
    if int(days):
        return end - timedelta(days=int(days) - 1), end
    first = conn.execute("SELECT MIN(date(created_at)) FROM orders").fetchone()[0]
    return (analytics.date.fromisoformat(first) if first else end), end


def _sales(conn, days):
    start, end = period_of(conn, days)
    daily = analytics.daily_totals(conn, start, end)
    for i in range((end - start).days + 1):
        day = (start + timedelta(days=i)).isoformat()
        revenue, orders = daily.get(day, (0, 0))
        yield [day, round(revenue, 2), CURRENCY, orders]


def _grouped(fetch, qty_key):
    def rows(conn, days):
        for r in fetch(conn, analytics.since_of(days)):
            yield [r["label"], r[qty_key], round(r["revenue"] or 0, 2), CURRENCY]
    return rows


def _products(conn, days):
    for r in analytics.top_products(conn, analytics.since_of(days), BIG):
        yield [r["name"], r["qty"], round(r["revenue"] or 0, 2), CURRENCY]


def _image_searches(conn, days):
    """Une ligne par jour : recherches, sans résultat, durée médiane, similarité moyenne du 1er résultat (mêmes définitions que la page)."""
    end = analytics.today()
    if int(days):
        start = end - timedelta(days=int(days) - 1)
    else:
        first = conn.execute("SELECT MIN(date(created_at)) FROM visual_searches").fetchone()[0]
        start = analytics.date.fromisoformat(first) if first else end
    rows = analytics._search_rows(conn, start, end)
    by_day = {}
    for r in rows:
        by_day.setdefault(r["d"], []).append(r)
    for i in range((end - start).days + 1):
        day = (start + timedelta(days=i)).isoformat()
        group = by_day.get(day, [])
        durations = [r["duration_ms"] for r in group if r["duration_ms"] is not None]
        scores = [r["top_score"] for r in group if r["top_score"] is not None]
        yield [day, len(group), sum(1 for r in group if r["found"] == 0), round(analytics.median(durations)) if durations else None,
               round(sum(scores) / len(scores) * 100, 1) if scores else None]


def _image_votes(conn, days):
    """Votes « pertinent / non pertinent » par produit sur la période (le plus mal noté d'abord)."""
    start = analytics.since_of(days)
    for r in conn.execute("""SELECT p.name, SUM(f.vote = 1) AS up, SUM(f.vote = -1) AS down FROM search_feedback f JOIN products p ON p.id = f.product_id
                             WHERE date(f.created_at) >= ? GROUP BY p.id ORDER BY down DESC, up DESC, p.name""", (start,)):
        yield [r["name"], r["up"], r["down"], round(r["up"] / (r["up"] + r["down"]) * 100, 1)]


DATASETS = {
    "sales": dict(label="Ventes par jour", stem="ventes-par-jour", headers=["Date", "Chiffre d’affaires", "Devise", "Commandes"], rows=_sales),
    "products": dict(label="Produits vendus", stem="produits-vendus", headers=["Produit", "Quantité vendue", "Chiffre d’affaires", "Devise"], rows=_products),
    "categories": dict(label="Catégories", stem="categories", headers=["Catégorie", "Quantité vendue", "Chiffre d’affaires", "Devise"],
                       rows=_grouped(analytics.by_category, "qty")),
    "cities": dict(label="Villes", stem="villes", headers=["Ville", "Commandes", "Chiffre d’affaires", "Devise"],
                   rows=lambda conn, days: ([r["label"], r["orders"], round(r["revenue"] or 0, 2), CURRENCY] for r in analytics.by_city(conn, analytics.since_of(days), BIG))),
    "image_searches": dict(label="Recherches par image (par jour)", stem="recherches-image-par-jour",
                           headers=["Date", "Recherches", "Sans résultat", "Durée médiane (ms)", "Similarité moyenne du 1er résultat (%)"], rows=_image_searches),
    "image_votes": dict(label="Votes par produit", stem="votes-recherche-image", headers=["Produit", "Pertinent", "Non pertinent", "Satisfaction (%)"], rows=_image_votes),
    "payments": dict(label="Modes de paiement", stem="paiements", headers=["Mode de paiement", "Commandes", "Chiffre d’affaires", "Devise"],
                     rows=lambda conn, days: ([r["label"], r["orders"], round(r["revenue"] or 0, 2), CURRENCY] for r in analytics.by_payment(conn, analytics.since_of(days)))),
}


def filename(stem, start, end, ext):
    """Nom explicite et daté : ventes-par-jour_2026-10-29_2026-11-27.csv"""
    return "%s_%s_%s.%s" % (stem, start.isoformat(), end.isoformat(), ext)
