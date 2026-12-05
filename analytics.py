"""Chiffres de l'administration (tableau de bord, analytique, recherche par image, rapports), sans Flask.

« Chiffre d'affaires » = commandes ni annulées ni retournées. Les dates sont en UTC ('AAAA-MM-JJ HH:MM:SS').
"""
import json
import math
from collections import Counter
from datetime import date, datetime, timedelta
from statistics import median

VALID = "o.status NOT IN ('Annulée', 'Retournée')"
PERIODS = {"7": "7 jours", "30": "30 jours", "90": "90 jours", "365": "12 mois", "0": "Tout"}


def today():
    return date.today()


def since_of(days):
    """Date de début ('AAAA-MM-JJ') pour une période en jours ; 0 = depuis toujours."""
    days = int(days)
    return (today() - timedelta(days=days - 1)).isoformat() if days else "0000-00-00"


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def period_totals(conn, start, end="9999-99-99"):
    r = conn.execute("""SELECT COALESCE(SUM(total), 0) AS revenue, COUNT(*) AS orders FROM orders o
                        WHERE """ + VALID + " AND date(o.created_at) BETWEEN ? AND ?", (start, end)).fetchone()
    return dict(revenue=r["revenue"], orders=r["orders"], basket=(r["revenue"] / r["orders"]) if r["orders"] else 0)


def kpis(conn):
    """Chiffres clés : aujourd'hui, 7 jours, 30 jours (avec évolution face aux 30 jours précédents)."""
    t = today()
    d = lambda n: (t - timedelta(days=n)).isoformat()                        # noqa: E731
    cur30, prev30 = period_totals(conn, d(29), t.isoformat()), period_totals(conn, d(59), d(30))
    change = ((cur30["revenue"] - prev30["revenue"]) / prev30["revenue"] * 100) if prev30["revenue"] else None
    return dict(today=period_totals(conn, t.isoformat(), t.isoformat()), week=period_totals(conn, d(6), t.isoformat()),
                month=cur30, change=change,
                customers=one(conn, "SELECT COUNT(*) FROM users WHERE is_admin = 0"),
                new_customers=one(conn, "SELECT COUNT(*) FROM users WHERE is_admin = 0 AND date(created_at) >= ?", d(29)),
                products=one(conn, "SELECT COUNT(*) FROM products WHERE active = 1"),
                archived=one(conn, "SELECT COUNT(*) FROM products WHERE active = 0"))


def alerts(conn, low_stock):
    """Ce qui demande une action : chaque entrée (clé, nombre, texte, lien admin)."""
    rows = [("to_prepare", one(conn, "SELECT COUNT(*) FROM orders WHERE status = 'Confirmée'"), "commande(s) à préparer", "admin.orders", {"status": "Confirmée"}),
            ("returns", one(conn, "SELECT COUNT(*) FROM orders WHERE status = 'Retour demandé'"), "demande(s) de retour", "admin.orders", {"status": "Retour demandé"}),
            ("out", one(conn, "SELECT COUNT(*) FROM products WHERE active = 1 AND stock = 0"), "produit(s) en rupture", "admin.stock", {"filter": "out"}),
            ("low", one(conn, "SELECT COUNT(*) FROM products WHERE active = 1 AND stock > 0 AND stock <= ?", low_stock), "produit(s) en stock bas", "admin.stock", {"filter": "low"}),
            ("messages", one(conn, "SELECT COUNT(*) FROM contact_messages WHERE handled = 0"), "message(s) non traité(s)", "admin.messages", {}),
            ("bad", len(badly_rated(conn)), "produit(s) mal noté(s) en recherche image", "admin.image_search", {})]
    return [r for r in rows if r[1]]


def badge_counts(conn, low_stock):
    """Compteurs du menu latéral : une seule requête agrégée (+ produits mal notés).
    {orders: à préparer, returns: demandes de retour, stock: ruptures + stock bas, messages: non traités, bad: produits mal notés}."""
    row = conn.execute("""SELECT (SELECT COUNT(*) FROM orders WHERE status = 'Confirmée'),
                                 (SELECT COUNT(*) FROM orders WHERE status = 'Retour demandé'),
                                 (SELECT COUNT(*) FROM products WHERE active = 1 AND stock <= ?),
                                 (SELECT COUNT(*) FROM contact_messages WHERE handled = 0)""", (low_stock,)).fetchone()
    return {"orders": row[0], "returns": row[1], "stock": row[2], "messages": row[3], "bad": len(badly_rated(conn))}


def sales_by_day(conn, days):
    """Une ligne par jour (zéros compris) : [{day, revenue, orders}]. `days` : 7, 30, 90, 365 ; 0 -> 90 derniers jours."""
    days = int(days) or 90
    start = (today() - timedelta(days=days - 1))
    got = {r["d"]: r for r in conn.execute("""SELECT date(created_at) AS d, SUM(total) AS revenue, COUNT(*) AS orders FROM orders o
                                              WHERE """ + VALID + " AND date(created_at) >= ? GROUP BY d", (start.isoformat(),))}
    out = []
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        row = got.get(day)
        out.append(dict(day=day, revenue=row["revenue"] if row else 0, orders=row["orders"] if row else 0))
    return out


# ----------------------------------------------------------------------------- courbes (schéma commun des graphiques)
RANGES = (7, 30, 90, 365)
GRANULARITIES = ("day", "week", "month")
COMPARE_MODES = ("none", "prev", "year")


def delta_pct(current, previous):
    """Évolution en % ; None si la référence est nulle (pas de division par zéro, pas de « +inf % »)."""
    return None if not previous else (current - previous) / previous * 100


def bucket_start(day, granularity):
    """Premier jour du seau qui contient `day` : le jour, le lundi de la semaine ou le 1er du mois."""
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    if granularity == "month":
        return day.replace(day=1)
    return day


def _shift_year(day):
    try:
        return day.replace(year=day.year - 1)
    except ValueError:                                                       # 29 février
        return day.replace(year=day.year - 1, day=28)


def compare_window(start, end, mode):
    """Fenêtre de comparaison : 'prev' = période de même durée juste avant, 'year' = mêmes dates un an plus tôt, 'none' -> None."""
    if mode == "prev":
        n = (end - start).days + 1
        return start - timedelta(days=n), start - timedelta(days=1)
    if mode == "year":
        return _shift_year(start), _shift_year(end)
    return None


def daily_totals(conn, start, end):
    """{'AAAA-MM-JJ': (chiffre d'affaires, commandes)} entre deux dates incluses (une seule requête agrégée)."""
    rows = conn.execute("""SELECT date(o.created_at) AS d, SUM(o.total) AS revenue, COUNT(*) AS orders FROM orders o
                           WHERE """ + VALID + " AND date(o.created_at) BETWEEN ? AND ? GROUP BY d",
                        (start.isoformat(), end.isoformat())).fetchall()
    return {r["d"]: (r["revenue"] or 0, r["orders"]) for r in rows}


def bucketize(daily, start, end, granularity):
    """Regroupe les totaux quotidiens en seaux continus (zéros compris) : (étiquettes ISO, CA, commandes).
    L'étiquette d'un seau est son premier jour, ramené à `start` pour un seau partiel."""
    order, revenue, orders = [], {}, {}
    for i in range((end - start).days + 1):
        day = start + timedelta(days=i)
        label = max(bucket_start(day, granularity), start).isoformat()
        if label not in revenue:
            order.append(label)
            revenue[label], orders[label] = 0, 0
        rev, n = daily.get(day.isoformat(), (0, 0))
        revenue[label] += rev
        orders[label] += n
    return order, [round(revenue[k], 2) for k in order], [orders[k] for k in order]


def _fit(values, n):
    """Aligne une série de comparaison sur n points (complète avec None / tronque)."""
    return (list(values) + [None] * n)[:n]


def sales_trend(conn, days=30, granularity="day", compare="none", end=None):
    """Courbe du chiffre d'affaires et des commandes sur les `days` derniers jours (jusqu'à `end`, par défaut aujourd'hui).

    Schéma commun des graphiques de l'admin :
      labels          dates ISO (début de chaque seau), séries alignées dessus
      series          [{key, label, unit, values}]  (période courante)
      compare_series  même forme + labels propres à la période de comparaison, ou None
      totals          revenue, orders, basket (+ compare_* et delta_*_pct si comparaison)
    Aucune valeur n'est inventée : les seaux sans commande valent 0 ; un point de comparaison manquant vaut None."""
    if granularity not in GRANULARITIES or compare not in COMPARE_MODES or not 1 <= int(days) <= 800:
        raise ValueError("paramètre de courbe invalide")
    days = int(days)
    end = end or today()
    start = end - timedelta(days=days - 1)
    labels, revenue, orders = bucketize(daily_totals(conn, start, end), start, end, granularity)
    total_rev, total_orders = round(sum(revenue), 2), sum(orders)
    totals = dict(revenue=total_rev, orders=total_orders, basket=round(total_rev / total_orders, 2) if total_orders else 0)
    out = dict(granularity=granularity, range=dict(**{"from": start.isoformat(), "to": end.isoformat()}, days=days), labels=labels,
               series=[dict(key="revenue", label="Chiffre d’affaires", unit="MAD", values=revenue),
                       dict(key="orders", label="Commandes", unit="commandes", values=orders)],
               compare=None, compare_series=None, totals=totals)
    window = compare_window(start, end, compare)
    if window:
        c_labels, c_rev, c_orders = bucketize(daily_totals(conn, *window), window[0], window[1], granularity)
        n, c_total_rev, c_total_orders = len(labels), round(sum(c_rev), 2), sum(c_orders)
        out["compare"] = dict(mode=compare, **{"from": window[0].isoformat(), "to": window[1].isoformat()})
        out["compare_series"] = [dict(key="revenue", label="Chiffre d’affaires (comparaison)", unit="MAD", values=_fit(c_rev, n), labels=_fit(c_labels, n)),
                                 dict(key="orders", label="Commandes (comparaison)", unit="commandes", values=_fit(c_orders, n), labels=_fit(c_labels, n))]
        totals.update(compare_revenue=c_total_rev, compare_orders=c_total_orders,
                      delta_revenue_pct=delta_pct(total_rev, c_total_rev), delta_orders_pct=delta_pct(total_orders, c_total_orders))
    return out


# ----------------------------------------------------------------------------- tableau de bord : indicateurs avec delta et sparkline
DASH_RANGES = (1, 7, 30, 90, 365)
BAD_STATUSES = "('Annulée', 'Retournée', 'Retour demandé')"
# clé, libellé, format, sens favorable, additif (sparkline sommée), définition (infobulle)
KPI_DEFS = (
    ("revenue", "Chiffre d’affaires", "mad", "up", True, "Somme des commandes ni annulées ni retournées sur la période."),
    ("orders", "Commandes", "int", "up", True, "Nombre de commandes ni annulées ni retournées sur la période."),
    ("basket", "Panier moyen", "mad", "up", False, "Chiffre d’affaires ÷ nombre de commandes."),
    ("new_customers", "Nouveaux clients", "int", "up", True, "Comptes clients créés sur la période."),
    ("conversion", "Taux de conversion", "pct", "up", False, "Clients ayant commandé sur la période ÷ clients inscrits à la fin de la période (les visites ne sont pas mesurées)."),
    ("cancel_rate", "Annulations et retours", "pct", "down", False, "(Commandes annulées + retours) ÷ toutes les commandes de la période."),
    ("searches", "Recherches par image", "int", "up", True, "Recherches enregistrées dans l’historique de recherche par image."),
    ("satisfaction", "Satisfaction recherche image", "pct", "up", False, "Votes « pertinent » ÷ total des votes sur la période."),
)


def fmt_int(value):
    return "{:,.0f}".format(value).replace(",", "\u00a0")


def fmt_mad(value):
    return fmt_int(value) + "\u00a0MAD"


def fmt_ms(value):
    return fmt_int(value) + "\u00a0ms"


def fmt_pct(value, digits=1):
    return ("{:.%df}" % digits).format(value).replace(".", ",") + "\u00a0%"


def fmt_value(value, kind):
    if value is None:
        return "—"
    return {"mad": fmt_mad, "int": fmt_int, "pct": fmt_pct, "ms": fmt_ms}[kind](value)


def spark_path(values, width=96, height=28, pad=2):
    """Tracé SVG ('M x y L x y …') d'une sparkline ; les valeurs None coupent la ligne. Vide s'il y a moins de 2 points."""
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(pts) < 2:
        return ""
    lo, hi, n = min(v for _, v in pts), max(v for _, v in pts), max(len(values) - 1, 1)
    out, prev = [], None
    for i, v in pts:
        x = pad + (width - 2 * pad) * i / n
        y = height / 2 if hi == lo else height - pad - (height - 2 * pad) * (v - lo) / (hi - lo)
        out.append("%s%.1f %.1f" % ("L" if prev == i - 1 else "M", x, y))
        prev = i
    return " ".join(out)


def _downsample(values, additive, target=30):
    """Réduit une série quotidienne à `target` points au plus (somme ou moyenne des valeurs connues de chaque paquet)."""
    if len(values) <= target:
        return values
    size, out = math.ceil(len(values) / target), []
    for i in range(0, len(values), size):
        known = [v for v in values[i:i + size] if v is not None]
        out.append(None if not known else (sum(known) if additive else sum(known) / len(known)))
    return out


def _by_day(conn, sql, start, end):
    return {r[0]: tuple(r)[1:] for r in conn.execute(sql, (start.isoformat(), end.isoformat()))}


def _metrics(conn, start, end):
    """Valeur totale et série quotidienne (liste, None = non défini ce jour-là) de chaque indicateur sur [start, end]."""
    days = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    sales = daily_totals(conn, start, end)
    new_c = _by_day(conn, "SELECT date(created_at), COUNT(*) FROM users WHERE is_admin = 0 AND date(created_at) BETWEEN ? AND ? GROUP BY 1", start, end)
    buyers = _by_day(conn, "SELECT date(o.created_at), COUNT(DISTINCT o.user_id) FROM orders o WHERE " + VALID + " AND date(o.created_at) BETWEEN ? AND ? GROUP BY 1", start, end)
    allo = _by_day(conn, "SELECT date(created_at), COUNT(*), SUM(status IN " + BAD_STATUSES + ") FROM orders WHERE date(created_at) BETWEEN ? AND ? GROUP BY 1", start, end)
    srch = _by_day(conn, "SELECT date(created_at), COUNT(*) FROM visual_searches WHERE date(created_at) BETWEEN ? AND ? GROUP BY 1", start, end)
    vote = _by_day(conn, "SELECT date(created_at), SUM(vote = 1), COUNT(*) FROM search_feedback WHERE date(created_at) BETWEEN ? AND ? GROUP BY 1", start, end)
    customers = one(conn, "SELECT COUNT(*) FROM users WHERE is_admin = 0 AND date(created_at) <= ?", end.isoformat())
    buyers_total = one(conn, "SELECT COUNT(DISTINCT o.user_id) FROM orders o WHERE " + VALID + " AND date(o.created_at) BETWEEN ? AND ?", start.isoformat(), end.isoformat())
    rev = [sales.get(d, (0, 0))[0] for d in days]
    nb = [sales.get(d, (0, 0))[1] for d in days]
    all_total, bad_total = sum(v[0] for v in allo.values()), sum(v[1] or 0 for v in allo.values())
    up_total, vote_total = sum(v[0] or 0 for v in vote.values()), sum(v[1] for v in vote.values())
    total_rev, total_orders = sum(rev), sum(nb)
    return {
        "revenue": (total_rev, rev),
        "orders": (total_orders, nb),
        "basket": (total_rev / total_orders if total_orders else 0, [r / n if n else None for r, n in zip(rev, nb)]),
        "new_customers": (sum(v[0] for v in new_c.values()), [new_c.get(d, (0,))[0] for d in days]),
        "conversion": (buyers_total / customers * 100 if customers else 0, [buyers.get(d, (0,))[0] / customers * 100 if customers else None for d in days]),
        "cancel_rate": (bad_total / all_total * 100 if all_total else 0, [(allo[d][1] or 0) / allo[d][0] * 100 if d in allo else None for d in days]),
        "searches": (sum(v[0] for v in srch.values()), [srch.get(d, (0,))[0] for d in days]),
        "satisfaction": (up_total / vote_total * 100 if vote_total else None, [(vote[d][0] or 0) / vote[d][1] * 100 if d in vote else None for d in days]),
    }


def _delta(kind, good_when, current, previous):
    """(valeur, texte, ton) de l'évolution : % pour les montants et compteurs, points pour les taux. Ton : good / bad / neutral."""
    if current is None or previous is None or (kind != "pct" and not previous):
        return None, "n/d", "neutral"
    value = (current - previous) if kind == "pct" else delta_pct(current, previous)
    if round(value, 1) == 0:
        return 0.0, "0\u00a0" + ("pt" if kind == "pct" else "%"), "neutral"
    text = ("+" if value > 0 else "\u2212") + ("{:.1f}".format(abs(value))).replace(".", ",") + "\u00a0" + ("pt" if kind == "pct" else "%")
    return round(value, 1), text, "good" if (value > 0) == (good_when == "up") else "bad"


def dashboard_data(conn, days=30, compare="none", end=None):
    """Indicateurs du tableau de bord : 8 cartes (valeur formatée, évolution face à la comparaison, sparkline ≤ 30 points).
    Les textes (display, delta_text) sont formatés ICI, une seule fois : le serveur et le navigateur affichent la même chose."""
    if int(days) not in DASH_RANGES or compare not in COMPARE_MODES:
        raise ValueError("période invalide")
    days, end = int(days), end or today()
    start = end - timedelta(days=days - 1)
    cur = _metrics(conn, start, end)
    window = compare_window(start, end, compare)
    prev = _metrics(conn, *window) if window else None
    cards = []
    for key, label, kind, good_when, additive, help_text in KPI_DEFS:
        value = cur[key][0]
        d_value, d_text, tone = _delta(kind, good_when, value, prev[key][0]) if prev else (None, "", "neutral")
        spark = _downsample(cur[key][1], additive)
        cards.append(dict(key=key, label=label, help=help_text, kind=kind, value=None if value is None else round(value, 2), display=fmt_value(value, kind),
                          delta=d_value, delta_text=d_text, tone=tone, has_compare=prev is not None,
                          compare_display=fmt_value(prev[key][0], kind) if prev else None, spark=spark_path(spark)))
    return dict(range={"from": start.isoformat(), "to": end.isoformat(), "days": days},
                compare={"mode": compare, "from": window[0].isoformat(), "to": window[1].isoformat()} if window else None, kpis=cards)


def status_counts_period(conn, start, end):
    """[(statut, nombre)] des commandes créées dans [start, end] (dates ISO), plus nombreux d'abord."""
    return [(r["status"], r["n"]) for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM orders WHERE date(created_at) BETWEEN ? AND ? GROUP BY status ORDER BY n DESC", (start, end))]


def relative_time(stamp, now=None):
    """'il y a 12 min' à partir d'un horodatage UTC 'AAAA-MM-JJ HH:MM:SS'."""
    try:
        then = datetime.strptime(stamp[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ""
    seconds = int(((now or datetime.utcnow()) - then).total_seconds())
    if seconds < 60:
        return "à l’instant"
    if seconds < 3600:
        return "il y a %d min" % (seconds // 60)
    if seconds < 86400:
        return "il y a %d h" % (seconds // 3600)
    if seconds < 86400 * 30:
        return "il y a %d j" % (seconds // 86400)
    return "le " + then.strftime("%d/%m/%Y")


def recent_orders(conn, limit=8):
    return [dict(id=r["id"], ref="VIS-%05d" % r["id"], name=r["name"], status=r["status"], total=fmt_mad(r["total"]), ago=relative_time(r["created_at"]))
            for r in conn.execute("""SELECT o.id, o.total, o.status, o.created_at, u.name FROM orders o JOIN users u ON u.id = o.user_id
                                     ORDER BY o.id DESC LIMIT ?""", (limit,))]


def _grouped(conn, column, since, limit=None):
    sql = ("SELECT COALESCE(%s, 'Non classé') AS label, SUM(oi.quantity) AS qty, SUM(oi.quantity * oi.unit_price) AS revenue "
           "FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id "
           "WHERE %s AND date(o.created_at) >= ? GROUP BY label ORDER BY revenue DESC" % (column, VALID))
    return conn.execute(sql + (" LIMIT %d" % limit if limit else ""), (since,)).fetchall()


def by_category(conn, since):
    return _grouped(conn, "p.category", since)


def by_subcategory(conn, since, limit=12):
    return _grouped(conn, "p.category || ' / ' || p.subcategory", since, limit) if conn.execute(
        "SELECT 1 FROM products WHERE subcategory IS NOT NULL LIMIT 1").fetchone() else []


def top_products(conn, since, limit=10):
    return conn.execute("""SELECT p.id, p.name, SUM(oi.quantity) AS qty, SUM(oi.quantity * oi.unit_price) AS revenue
                           FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id
                           WHERE """ + VALID + """ AND date(o.created_at) >= ? GROUP BY p.id ORDER BY qty DESC, revenue DESC LIMIT ?""",
                        (since, limit)).fetchall()


def by_city(conn, since, limit=10):
    return conn.execute("""SELECT COALESCE(city, '—') AS label, COUNT(*) AS orders, SUM(total) AS revenue FROM orders o
                           WHERE """ + VALID + " AND date(created_at) >= ? GROUP BY label ORDER BY revenue DESC LIMIT ?", (since, limit)).fetchall()


def by_payment(conn, since):
    return conn.execute("""SELECT payment_method AS label, COUNT(*) AS orders, SUM(total) AS revenue FROM orders o
                           WHERE """ + VALID + " AND date(created_at) >= ? GROUP BY label ORDER BY orders DESC", (since,)).fetchall()


def cancellations(conn, since):
    """Annulations et retours de la période, avec les motifs saisis."""
    n_all = one(conn, "SELECT COUNT(*) FROM orders WHERE date(created_at) >= ?", since)
    cancelled = one(conn, "SELECT COUNT(*) FROM orders WHERE status = 'Annulée' AND date(created_at) >= ?", since)
    returned = one(conn, "SELECT COUNT(*) FROM orders WHERE status IN ('Retour demandé', 'Retournée') AND date(created_at) >= ?", since)
    reasons = conn.execute("""SELECT TRIM(COALESCE(cancel_reason, return_reason)) AS reason, COUNT(*) AS n FROM orders
                              WHERE status IN ('Annulée', 'Retour demandé', 'Retournée') AND date(created_at) >= ?
                                AND TRIM(COALESCE(cancel_reason, return_reason, '')) != '' GROUP BY reason ORDER BY n DESC LIMIT 8""", (since,)).fetchall()
    return dict(total=n_all, cancelled=cancelled, returned=returned,
                rate=((cancelled + returned) / n_all * 100) if n_all else 0, reasons=reasons)


def status_counts(conn):
    return {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) AS n FROM orders GROUP BY status")}


# ----------------------------------------------------------------------------- recherche par image
def badly_rated(conn, min_votes=2):
    """Produits qui reviennent en résultat mais sont jugés « pas pertinents » (au moins `min_votes` votes, majorité négative)."""
    return conn.execute("""SELECT p.id, p.name, SUM(f.vote = 1) AS up, SUM(f.vote = -1) AS down FROM search_feedback f
                           JOIN products p ON p.id = f.product_id GROUP BY p.id
                           HAVING COUNT(*) >= ? AND SUM(f.vote = -1) > SUM(f.vote = 1) ORDER BY down DESC LIMIT 20""", (min_votes,)).fetchall()


def search_stats(conn, since):
    searches = one(conn, "SELECT COUNT(*) FROM visual_searches WHERE date(created_at) >= ?", since)
    up = one(conn, "SELECT COUNT(*) FROM search_feedback WHERE vote = 1 AND date(created_at) >= ?", since)
    down = one(conn, "SELECT COUNT(*) FROM search_feedback WHERE vote = -1 AND date(created_at) >= ?", since)
    empty = one(conn, "SELECT COUNT(*) FROM visual_searches WHERE ranked = '[]' AND date(created_at) >= ?", since)
    per_day = {r["d"]: r["n"] for r in conn.execute(
        "SELECT date(created_at) AS d, COUNT(*) AS n FROM visual_searches WHERE date(created_at) >= ? GROUP BY d", (since,))}
    days = 30 if since == "0000-00-00" else max(1, (today() - date.fromisoformat(since)).days + 1)
    days = min(days, 90)
    start = today() - timedelta(days=days - 1)
    series = [dict(day=(start + timedelta(days=i)).isoformat(), revenue=per_day.get((start + timedelta(days=i)).isoformat(), 0)) for i in range(days)]
    return dict(searches=searches, up=up, down=down, empty=empty, votes=up + down,
                satisfaction=(up / (up + down) * 100) if up + down else None, series=series)


def feedback_precision(conn, ks=(1, 3, 5)):
    """Precision@K mesurée sur les votes réels des clients : pour chaque recherche (query_hash) ayant des votes,
    part de résultats jugés pertinents. Ne s'applique qu'aux résultats votés (un échantillon, pas tout le catalogue).
    Retourne {k: précision ou None} calculée sur les `k` premiers résultats VOTÉS de chaque recherche."""
    per_query = {}
    for r in conn.execute("SELECT query_hash, vote FROM search_feedback ORDER BY query_hash, id"):
        per_query.setdefault(r["query_hash"], []).append(r["vote"] == 1)
    out = {}
    for k in ks:
        rows = [votes[:k] for votes in per_query.values() if len(votes) >= 1]
        flat = [v for votes in rows for v in votes]
        out[k] = (sum(flat) / len(flat)) if flat else None
    return dict(by_k=out, queries=len(per_query), votes=sum(len(v) for v in per_query.values()))


def recent_searches_count(conn):
    return one(conn, "SELECT COUNT(*) FROM visual_searches")


def ranked_ids(raw):
    try:
        return [int(pid) for pid, _ in json.loads(raw)]
    except (ValueError, TypeError):
        return []


# ----------------------------------------------------------------------------- page « Recherche par image » (étape 9)
SEARCH_RANGES = (7, 30, 90, 365)
SCORE_BINS = 10                                   # tranches de 10 points de similarité : 0-10 %, …, 90-100 %
LATENCY_EDGES = (150, 300, 500, 800)              # ms : < 150, 150-300, 300-500, 500-800, ≥ 800
SOURCE_LABELS = {"upload": "Fichier importé", "camera": "Appareil photo", "crop": "Photo recadrée"}
RANK_MAX = 8                                      # précision par rang : rangs 1 à 8 (au-delà, trop peu de votes)
THIN_VOTES = 5                                    # en dessous, une précision par rang est signalée comme peu fiable
MIN_BAD_VOTES = 2
# clé, libellé, format, sens favorable, additif (sparkline sommée), définition (infobulle)
SEARCH_KPI_DEFS = (
    ("searches", "Recherches", "int", "up", True, "Recherches par image enregistrées sur la période (les aperçus des administrateurs ne sont pas comptés)."),
    ("empty_rate", "Sans résultat", "pct", "down", False, "Recherches qui n’ont affiché aucun produit (aucun résultat, ou tous sous le seuil de similarité) ÷ toutes les recherches."),
    ("median_ms", "Durée médiane", "ms", "down", False, "Durée de la moitié des recherches ou moins, mesurée côté serveur (moteur CBIR compris). La moyenne serait faussée par quelques recherches très lentes."),
    ("top_score", "Similarité du 1er résultat", "pct", "up", False, "Moyenne du meilleur score de chaque recherche, avant application du seuil. Une proximité entre vecteurs, pas une probabilité."),
    ("satisfaction", "Satisfaction", "pct", "up", False, "Votes « pertinent » ÷ total des votes de la période. Seuls les clients qui votent sont comptés : échantillon biaisé."),
    ("precision1", "Précision@1 (votes)", "pct", "up", False, "Part de votes « pertinent » parmi les votes donnés au 1er résultat. Les anciens votes sans rang sont ignorés."),
)


def percentile(sorted_values, p):
    """Percentile `p` (0-100) par interpolation linéaire d'une liste TRIÉE ; None si elle est vide."""
    if not sorted_values:
        return None
    pos = (len(sorted_values) - 1) * p / 100
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _search_rows(conn, start, end, with_ranked=False):
    """Recherches de [start, end] ; `found` = nombre de produits affichés (anciennes lignes : 0 si `ranked` est vide, sinon au moins 1)."""
    return conn.execute("""SELECT date(created_at) AS d, duration_ms, top_score, source, top_category, engine,
                                  COALESCE(result_count, CASE WHEN ranked = '[]' THEN 0 ELSE 1 END) AS found""" + (", ranked" if with_ranked else "") + """
                           FROM visual_searches WHERE date(created_at) BETWEEN ? AND ?""", (start.isoformat(), end.isoformat())).fetchall()


def _vote_rows(conn, start, end):
    return conn.execute("""SELECT date(created_at) AS d, product_id, vote, rank, score FROM search_feedback
                           WHERE date(created_at) BETWEEN ? AND ?""", (start.isoformat(), end.isoformat())).fetchall()


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _search_metrics(rows, votes, days):
    """Valeur de la période et série quotidienne (None = pas de mesure ce jour-là) de chaque indicateur de SEARCH_KPI_DEFS."""
    by_day, vote_day = {}, {}
    for r in rows:
        by_day.setdefault(r["d"], []).append(r)
    for v in votes:
        vote_day.setdefault(v["d"], []).append(v)

    def stats(group, vgroup):
        n, durations = len(group), [r["duration_ms"] for r in group if r["duration_ms"] is not None]
        scores, first = [r["top_score"] for r in group if r["top_score"] is not None], [v for v in vgroup if v["rank"] == 1]
        return {"searches": n,
                "empty_rate": sum(1 for r in group if r["found"] == 0) / n * 100 if n else None,
                "median_ms": median(durations) if durations else None,
                "top_score": _mean(scores) * 100 if scores else None,
                "satisfaction": sum(1 for v in vgroup if v["vote"] == 1) / len(vgroup) * 100 if vgroup else None,
                "precision1": sum(1 for v in first if v["vote"] == 1) / len(first) * 100 if first else None}

    total = stats(rows, votes)
    daily = [stats(by_day.get(d, []), vote_day.get(d, [])) for d in days]
    return {k: (total[k], [day[k] for day in daily]) for k in total}


def _search_trend(conn, start, end, days, compare):
    granularity = "day" if days <= 90 else "week"
    daily = {}
    for r in _search_rows(conn, start, end):
        n, empty = daily.get(r["d"], (0, 0))
        daily[r["d"]] = (n + 1, empty + (1 if r["found"] == 0 else 0))
    labels, searches, empty = bucketize(daily, start, end, granularity)
    out = dict(granularity=granularity, labels=labels, series=[dict(key="searches", label="Recherches", values=[int(v) for v in searches]),
                                                              dict(key="empty", label="Sans résultat", values=[int(v) for v in empty])],
               compare=None)
    window = compare_window(start, end, compare)
    if window:
        c_daily = {}
        for r in _search_rows(conn, *window):
            c_daily[r["d"]] = (c_daily.get(r["d"], (0, 0))[0] + 1, 0)
        c_labels, c_searches, _ = bucketize(c_daily, window[0], window[1], granularity)
        out["compare"] = dict(label="Recherches (comparaison)", labels=_fit(c_labels, len(labels)), values=_fit([int(v) for v in c_searches], len(labels)))
    return out


def _score_histogram(rows):
    counts = [0] * SCORE_BINS
    for r in rows:
        if r["top_score"] is not None:
            counts[min(int(r["top_score"] * SCORE_BINS), SCORE_BINS - 1)] += 1
    step = 100 // SCORE_BINS
    return [dict(label="%d–%d %%" % (i * step, (i + 1) * step), count=n, **{"from": i * step / 100, "to": (i + 1) * step / 100}) for i, n in enumerate(counts)]


def _latency(rows):
    values = sorted(r["duration_ms"] for r in rows if r["duration_ms"] is not None)
    edges, counts = LATENCY_EDGES, [0] * (len(LATENCY_EDGES) + 1)
    for v in values:
        counts[sum(1 for e in edges if v >= e)] += 1
    names = ["< %d ms" % edges[0]] + ["%d–%d ms" % (a, b) for a, b in zip(edges, edges[1:])] + ["≥ %d ms" % edges[-1]]
    p50, p95 = percentile(values, 50), percentile(values, 95)
    return dict(count=len(values), p50=None if p50 is None else round(p50), p95=None if p95 is None else round(p95), max=values[-1] if values else None,
                p50_display=fmt_value(p50, "ms"), p95_display=fmt_value(p95, "ms"), buckets=[dict(label=n, count=c) for n, c in zip(names, counts)])


def _shares(counter, labels=None, limit=6):
    total = sum(counter.values())
    return [dict(key=k, label=(labels or {}).get(k, k), count=n, share=round(n / total * 100, 1), display=fmt_pct(n / total * 100, 0)) for k, n in counter.most_common(limit)] if total else []


def _precision_by_rank(votes):
    per = {}
    for v in votes:
        if v["rank"] and v["rank"] <= RANK_MAX:
            up, down = per.get(v["rank"], (0, 0))
            per[v["rank"]] = (up + (v["vote"] == 1), down + (v["vote"] == -1))
    return [dict(rank=r, up=up, down=down, votes=up + down, thin=up + down < THIN_VOTES, value=round(up / (up + down) * 100, 1),
                 display=fmt_pct(up / (up + down) * 100, 0))
            for r, (up, down) in sorted(per.items())]


def _products_found(conn, rows, votes, limit=8):
    """Produits les plus affichés (5 premières positions des résultats) avec leurs votes ; {id, name, count, up, down, satisfaction}."""
    seen = Counter()
    for r in rows:
        for pid in ranked_ids(r["ranked"])[:5]:
            seen[pid] += 1
    if not seen:
        return []
    top = seen.most_common(limit)
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM products WHERE id IN (%s)" % ",".join("?" * len(top)), [pid for pid, _ in top])}
    tally = {}
    for v in votes:
        up, down = tally.get(v["product_id"], (0, 0))
        tally[v["product_id"]] = (up + (v["vote"] == 1), down + (v["vote"] == -1))
    out = []
    for pid, n in top:
        up, down = tally.get(pid, (0, 0))
        out.append(dict(id=pid, name=names.get(pid, "Produit #%d" % pid), count=n, up=up, down=down,
                        satisfaction=fmt_pct(up / (up + down) * 100, 0) if up + down else "—"))
    return out


def badly_rated_period(conn, start, end, min_votes=MIN_BAD_VOTES, limit=8):
    """Produits jugés « pas pertinents » sur la période : au moins `min_votes` votes et plus de votes négatifs que positifs."""
    return [dict(id=r["id"], name=r["name"], up=r["up"], down=r["down"]) for r in conn.execute(
        """SELECT p.id, p.name, SUM(f.vote = 1) AS up, SUM(f.vote = -1) AS down FROM search_feedback f JOIN products p ON p.id = f.product_id
           WHERE date(f.created_at) BETWEEN ? AND ? GROUP BY p.id HAVING COUNT(*) >= ? AND SUM(f.vote = -1) > SUM(f.vote = 1)
           ORDER BY down DESC, up ASC LIMIT ?""", (start.isoformat(), end.isoformat(), min_votes, limit))]


def image_search_data(conn, days=30, compare="none", end=None, threshold=None):
    """Tout ce que montre la page « Recherche par image » pour une période (sans Flask ; les liens sont ajoutés par l'API).

    Schéma (documenté dans docs/ADMIN_API.md) : range, compare, has_data, kpis (6 cartes, même forme que le tableau de bord), trend,
    scores (histogramme du meilleur score + seuil), latency, sources, categories, precision (par rang), bad, found, engines, totals.
    `threshold` : {"mode": "absolute"|"relative", "min_score": 0-1, "ratio": 0-1} (réglage actuel) : sert à tracer le seuil sur l'histogramme."""
    if int(days) not in SEARCH_RANGES or compare not in COMPARE_MODES:
        raise ValueError("période invalide")
    days, end = int(days), end or today()
    start = end - timedelta(days=days - 1)
    day_list = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    rows, votes = _search_rows(conn, start, end, with_ranked=True), _vote_rows(conn, start, end)
    cur = _search_metrics(rows, votes, day_list)
    window = compare_window(start, end, compare)
    prev = None
    if window:
        prev_days = [(window[0] + timedelta(days=i)).isoformat() for i in range((window[1] - window[0]).days + 1)]
        prev = _search_metrics(_search_rows(conn, *window), _vote_rows(conn, *window), prev_days)
    cards = []
    for key, label, kind, good_when, additive, help_text in SEARCH_KPI_DEFS:
        value = cur[key][0]
        d_value, d_text, tone = _delta(kind, good_when, value, prev[key][0]) if prev else (None, "", "neutral")
        cards.append(dict(key=key, label=label, help=help_text, kind=kind, value=None if value is None else round(value, 2), display=fmt_value(value, kind),
                          delta=d_value, delta_text=d_text, tone=tone, has_compare=prev is not None,
                          compare_display=fmt_value(prev[key][0], kind) if prev else None, spark=spark_path(_downsample(cur[key][1], additive))))
    histogram = _score_histogram(rows)
    limit = threshold["min_score"] if threshold and threshold.get("mode") == "absolute" else None
    below = sum(1 for r in rows if limit is not None and r["top_score"] is not None and r["top_score"] < limit)
    return dict(
        range={"from": start.isoformat(), "to": end.isoformat(), "days": days},
        compare={"mode": compare, "from": window[0].isoformat(), "to": window[1].isoformat()} if window else None,
        has_data=bool(rows), kpis=cards, trend=_search_trend(conn, start, end, days, compare),
        scores=dict(bins=histogram, threshold=None if not threshold else dict(mode=threshold.get("mode"), value=limit, ratio=threshold.get("ratio")), below_threshold=below),
        latency=_latency(rows),
        sources=_shares(Counter(r["source"] or "upload" for r in rows), SOURCE_LABELS),
        categories=_shares(Counter(r["top_category"] for r in rows if r["top_category"]), limit=6),
        precision=_precision_by_rank(votes), bad=badly_rated_period(conn, start, end), found=_products_found(conn, rows, votes),
        engines=_shares(Counter(r["engine"] or "inconnu" for r in rows), limit=4),
        totals=dict(searches=len(rows), votes=len(votes), up=sum(1 for v in votes if v["vote"] == 1), down=sum(1 for v in votes if v["vote"] == -1)))


# ----------------------------------------------------------------------------- rapport mensuel
def month_report(conn, month):
    """Rapport d'un mois 'AAAA-MM' : totaux, ventilation, meilleurs produits, annulations."""
    start = month + "-01"
    y, m = int(month[:4]), int(month[5:7])
    end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    tot = period_totals(conn, start, end)
    q = lambda sql, *p: conn.execute(sql, p).fetchall()                      # noqa: E731
    rng = "date(o.created_at) BETWEEN ? AND ?"
    return dict(month=month, start=start, end=end, totals=tot,
                shipping=one(conn, "SELECT COALESCE(SUM(shipping), 0) FROM orders o WHERE %s AND %s" % (VALID, rng), start, end),
                discounts=one(conn, "SELECT COALESCE(SUM(discount), 0) FROM orders o WHERE %s AND %s" % (VALID, rng), start, end),
                categories=q("""SELECT p.category AS label, SUM(oi.quantity) AS qty, SUM(oi.quantity * oi.unit_price) AS revenue FROM order_items oi
                                JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id WHERE %s AND %s
                                GROUP BY p.category ORDER BY revenue DESC""" % (VALID, rng), start, end),
                products=q("""SELECT p.name, SUM(oi.quantity) AS qty, SUM(oi.quantity * oi.unit_price) AS revenue FROM order_items oi
                              JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id WHERE %s AND %s
                              GROUP BY p.id ORDER BY revenue DESC LIMIT 10""" % (VALID, rng), start, end),
                cancelled=one(conn, "SELECT COUNT(*) FROM orders o WHERE o.status = 'Annulée' AND %s" % rng, start, end),
                returned=one(conn, "SELECT COUNT(*) FROM orders o WHERE o.status IN ('Retour demandé','Retournée') AND %s" % rng, start, end),
                new_customers=one(conn, "SELECT COUNT(*) FROM users WHERE is_admin = 0 AND date(created_at) BETWEEN ? AND ?", start, end))
