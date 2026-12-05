"""Analytique approfondie (page /admin/analytics, 5 onglets) : fonctions pures sans Flask, une section = un dictionnaire JSON.

Sections : sales-detail · products · clients · geo · ops   (« sales » reste la courbe légère du tableau de bord, voir analytics.sales_trend).
Paramètres communs : days (7|30|90|365), compare (none|prev|year), granularity (day|week|month), category (filtre de l'onglet Produits).
Conventions : chiffre d'affaires = commandes ni annulées ni retournées (analytics.VALID), dates et heures en UTC (comme en base),
montants en MAD. Rien n'est inventé : mesure absente -> None, échantillon trop petit -> « available: false » avec la raison.
"""
import math
from datetime import timedelta

import analytics
from analytics import VALID, compare_window, daily_totals, delta_pct, one, sales_trend, today

SECTIONS = ("sales-detail", "products", "clients", "geo", "ops")
PEAK_THRESHOLD = 40            # % d'écart à la moyenne glissante pour annoter un pic ou un creux
MIN_HISTORY = 3                # points précédents nécessaires pour juger un pic
FORECAST_HORIZON = 30
FORECAST_HISTORY = 90          # jours d'historique utilisés
FORECAST_MIN_DAYS = 28
DELIVERY_TARGET = {"standard": 5, "express": 2}      # objectifs internes (jours) pour « livrées dans les temps » : à ajuster
BLOCKED_AFTER = {"Confirmée": 3, "Préparée": 3, "Expédiée": 7}     # jours avant qu'une commande soit jugée bloquée
RFM_SEGMENTS = ("Champions", "Fidèles", "Prometteurs", "À risque", "Dormants", "Autres")
WEEKDAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")


def _window(days, end):
    end = end or today()
    return end - timedelta(days=days - 1), end


def categories(conn):
    return [r[0] for r in conn.execute("SELECT DISTINCT category FROM products WHERE category IS NOT NULL ORDER BY 1")]


def _item_filter(category):
    """Fragment SQL et paramètres du filtre catégorie (au niveau des lignes de commande)."""
    return (" AND p.category = ?", (category,)) if category else ("", ())


# ----------------------------------------------------------------------------- ventes
def moving_average(values, window=7):
    """Moyenne mobile arrière sur `window` points (moins au début) ; None si aucun point connu."""
    out = []
    for i in range(len(values)):
        known = [v for v in values[max(0, i - window + 1):i + 1] if v is not None]
        out.append(round(sum(known) / len(known), 2) if known else None)
    return out


def detect_peaks(labels, values, granularity="day", threshold=PEAK_THRESHOLD, limit=3):
    """Pics et creux : écart (%) d'un point à la moyenne des 7 points qui le précèdent, au moins MIN_HISTORY points d'historique et une moyenne > 0.
    Retourne au plus `limit` pics et `limit` creux, les plus marqués d'abord : {index, label, kind, pct, text}."""
    found = []
    unit = {"day": "jours", "week": "semaines", "month": "mois"}[granularity]
    for i in range(MIN_HISTORY, len(values)):
        prev = [v for v in values[max(0, i - 7):i] if v is not None]
        if len(prev) < MIN_HISTORY or values[i] is None:
            continue
        mean = sum(prev) / len(prev)
        if mean <= 0:
            continue
        pct = (values[i] / mean - 1) * 100
        if abs(pct) >= threshold:
            found.append(dict(index=i, label=labels[i], kind="peak" if pct > 0 else "dip", pct=round(pct, 1),
                              text="%s%s %% vs moyenne des 7 %s précédents" % ("+" if pct > 0 else "−", ("%.0f" % abs(pct)), unit)))
    peaks = sorted((f for f in found if f["kind"] == "peak"), key=lambda f: -f["pct"])[:limit]
    dips = sorted((f for f in found if f["kind"] == "dip"), key=lambda f: f["pct"])[:limit]
    return sorted(peaks + dips, key=lambda f: f["index"])


def waterfall(conn, start, end):
    """Chiffre d'affaires : brut (avant remises, hors livraison) − remises + livraison = net (= somme des totaux de commande)."""
    row = conn.execute("""SELECT COALESCE(SUM(o.total - o.shipping + o.discount), 0) AS gross, COALESCE(SUM(o.discount), 0) AS discount,
                                 COALESCE(SUM(o.shipping), 0) AS shipping, COALESCE(SUM(o.total), 0) AS net
                          FROM orders o WHERE """ + VALID + " AND date(o.created_at) BETWEEN ? AND ?", (start.isoformat(), end.isoformat())).fetchone()
    gross, discount, shipping, net = (round(row[k], 2) for k in ("gross", "discount", "shipping", "net"))
    return dict(steps=[dict(key="gross", label="Brut", value=gross, kind="total"), dict(key="discount", label="Remises", value=-discount if discount else 0.0, kind="delta"),
                       dict(key="shipping", label="Livraison", value=shipping, kind="delta"), dict(key="net", label="Net", value=net, kind="total")],
                discount_rate=round(discount / gross * 100, 1) if gross else None)


def forecast(conn, end=None):
    """Prévision à 30 jours : tendance linéaire du CA désaisonnalisé × facteurs de jour de semaine, bande = ±1,96 écart-type des résidus.
    Estimation à lire comme telle ; indisponible sous 28 jours d'historique ou sans aucune vente."""
    end = end or today()
    start = end - timedelta(days=FORECAST_HISTORY - 1)
    daily = daily_totals(conn, start, end)
    first = one(conn, "SELECT MIN(date(created_at)) FROM orders")
    if not first or not daily:
        return dict(available=False, reason="Aucune vente sur les 90 derniers jours.")
    start = max(start, analytics.date.fromisoformat(first))
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    if len(days) < FORECAST_MIN_DAYS:
        return dict(available=False, reason="Historique insuffisant (%d jours, 28 nécessaires)." % len(days))
    y = [daily.get(d.isoformat(), (0, 0))[0] for d in days]
    mean_all = sum(y) / len(y)
    if mean_all <= 0:
        return dict(available=False, reason="Aucune vente sur la période d'historique.")
    factor = []
    for wd in range(7):
        vals = [v for d, v in zip(days, y) if d.weekday() == wd]
        factor.append(sum(vals) / len(vals) / mean_all if vals else 1.0)
    deseason = [v / (factor[d.weekday()] or 1) for d, v in zip(days, y)]
    n = len(deseason)
    mx, my = (n - 1) / 2, sum(deseason) / n
    sxx = sum((i - mx) ** 2 for i in range(n))
    slope = sum((i - mx) * (v - my) for i, v in enumerate(deseason)) / sxx if sxx else 0
    intercept = my - slope * mx
    fit = [(intercept + slope * i) * factor[d.weekday()] for i, d in enumerate(days)]
    sigma = math.sqrt(sum((a - b) ** 2 for a, b in zip(y, fit)) / max(n - 2, 1))
    labels, values, low, high = [], [], [], []
    for h in range(1, FORECAST_HORIZON + 1):
        day = end + timedelta(days=h)
        v = max(0.0, (intercept + slope * (n - 1 + h)) * factor[day.weekday()])
        labels.append(day.isoformat()); values.append(round(v, 2))
        low.append(round(max(0.0, v - 1.96 * sigma), 2)); high.append(round(v + 1.96 * sigma, 2))
    recent = days[-30:]
    return dict(available=True, horizon=FORECAST_HORIZON, history_days=n, history=dict(labels=[d.isoformat() for d in recent], values=[round(v, 2) for v in y[-30:]]), labels=labels, values=values, low=low, high=high, total=round(sum(values), 2),
                trend_per_day=round(slope, 2), weekly_factors=[round(f, 2) for f in factor],
                method="Tendance linéaire du CA quotidien désaisonnalisé (facteurs par jour de semaine) sur %d jours, prolongée de 30 jours ; "
                       "bande = ±1,96 écart-type des écarts observés. Estimation : elle ignore promotions, stocks et événements." % n)


def heatmap(conn, start, end):
    """Commandes par jour de semaine (lundi d'abord) × heure UTC, plus totaux par jour de semaine."""
    grid = [[0] * 24 for _ in range(7)]
    revenue = [0.0] * 7
    for r in conn.execute("""SELECT CAST(strftime('%w', o.created_at) AS INTEGER) AS w, CAST(strftime('%H', o.created_at) AS INTEGER) AS h,
                                    COUNT(*) AS n, SUM(o.total) AS rev FROM orders o WHERE """ + VALID + " AND date(o.created_at) BETWEEN ? AND ? GROUP BY w, h",
                          (start.isoformat(), end.isoformat())):
        wd = (r["w"] + 6) % 7                      # %w : 0 = dimanche -> 6 ; 1 = lundi -> 0
        grid[wd][r["h"]] += r["n"]
        revenue[wd] += r["rev"] or 0
    return dict(weekdays=list(WEEKDAYS), grid=grid, max=max((max(row) for row in grid), default=0),
                weekday_orders=[sum(row) for row in grid], weekday_revenue=[round(v, 2) for v in revenue])


def sales_detail(conn, days, compare, granularity, end=None):
    start, end = _window(days, end)
    trend = sales_trend(conn, days, granularity, compare, end)
    revenue = trend["series"][0]["values"]
    return dict(trend=trend, moving_average=moving_average(revenue), peaks=detect_peaks(trend["labels"], revenue, granularity),
                waterfall=waterfall(conn, start, end), forecast=forecast(conn, end), heatmap=heatmap(conn, start, end))


# ----------------------------------------------------------------------------- produits
def _product_rows(conn, start, end, category=None):
    frag, params = _item_filter(category)
    return conn.execute("""SELECT p.id, p.name, p.category, SUM(i.quantity) AS qty, SUM(i.quantity * i.unit_price) AS revenue
                           FROM order_items i JOIN orders o ON o.id = i.order_id JOIN products p ON p.id = i.product_id
                           WHERE """ + VALID + " AND date(o.created_at) BETWEEN ? AND ?" + frag + " GROUP BY p.id ORDER BY revenue DESC, p.id",
                        (start.isoformat(), end.isoformat()) + params).fetchall()


def pareto(rows):
    """Courbe de Pareto : part cumulée du CA par produit (du plus vendeur au moins vendeur) et classes ABC (A ≤ 80 %, B ≤ 95 %, C le reste)."""
    total = sum(r["revenue"] for r in rows)
    if not total:
        return dict(available=False, points=[], classes=[], total=0)
    cum, points, klass = 0.0, [], {"A": [0, 0.0], "B": [0, 0.0], "C": [0, 0.0]}
    for rank, r in enumerate(rows, 1):
        before = cum / total
        cum += r["revenue"]
        k = "A" if before < 0.80 else "B" if before < 0.95 else "C"
        klass[k][0] += 1
        klass[k][1] += r["revenue"]
        points.append(dict(rank=rank, name=r["name"], share=round(r["revenue"] / total * 100, 2), cumulative=round(cum / total * 100, 2), klass=k))
    return dict(available=True, total=round(total, 2), points=points,
                classes=[dict(key=k, products=v[0], share=round(v[1] / total * 100, 1)) for k, v in klass.items()])


def products_section(conn, days, compare, category=None, end=None):
    if category is not None and category not in categories(conn):
        raise ValueError("catégorie inconnue")
    start, end = _window(days, end)
    rows = _product_rows(conn, start, end, category)
    row = lambda r: dict(id=r["id"], name=r["name"], category=r["category"], qty=r["qty"], revenue=round(r["revenue"], 2))      # noqa: E731
    pw = compare_window(start, end, "prev")
    prev = {r["id"]: r["revenue"] for r in _product_rows(conn, pw[0], pw[1], category)}
    movers = [dict(row(r), previous=round(prev.get(r["id"], 0), 2), delta=round(r["revenue"] - prev.get(r["id"], 0), 2)) for r in rows]
    for p in {k for k in prev if k not in {r["id"] for r in rows}}:                      # vendus avant, plus du tout maintenant
        name = conn.execute("SELECT name, category FROM products WHERE id = ?", (p,)).fetchone()
        if name:
            movers.append(dict(id=p, name=name["name"], category=name["category"], qty=0, revenue=0.0, previous=round(prev[p], 2), delta=round(-prev[p], 2)))
    frag, params = _item_filter(category)
    unsold = conn.execute("""SELECT p.id, p.name, p.category, p.stock FROM products p WHERE p.active = 1""" + frag + """
                             AND p.id NOT IN (SELECT i.product_id FROM order_items i JOIN orders o ON o.id = i.order_id
                                              WHERE """ + VALID + """ AND date(o.created_at) BETWEEN ? AND ?) ORDER BY p.stock DESC, p.id""",
                          params + (start.isoformat(), end.isoformat())).fetchall()
    cat_now = {}
    for r in _product_rows(conn, start, end):                         # tableau par catégorie : jamais filtré par la catégorie choisie
        c = cat_now.setdefault(r["category"], [0, 0.0]); c[0] += r["qty"]; c[1] += r["revenue"]
    cat_prev = {}
    for r in _product_rows(conn, pw[0], pw[1]):
        cat_prev[r["category"]] = cat_prev.get(r["category"], 0) + r["revenue"]
    total_rev = sum(v[1] for v in cat_now.values())
    cats = [dict(label=k, qty=v[0], revenue=round(v[1], 2), share=round(v[1] / total_rev * 100, 1) if total_rev else 0,
                 previous=round(cat_prev.get(k, 0), 2), evolution=delta_pct(v[1], cat_prev.get(k, 0))) for k, v in sorted(cat_now.items(), key=lambda kv: -kv[1][1])]
    promos = [dict(code=r["code"], uses=r["uses"], revenue=round(r["revenue"], 2), discount=round(r["discount"], 2)) for r in conn.execute(
        """SELECT o.promo_code AS code, COUNT(*) AS uses, SUM(o.total) AS revenue, SUM(o.discount) AS discount FROM orders o
           WHERE """ + VALID + """ AND o.promo_code IS NOT NULL AND o.promo_code != '' AND date(o.created_at) BETWEEN ? AND ?
           GROUP BY o.promo_code ORDER BY uses DESC""", (start.isoformat(), end.isoformat()))]
    return dict(category=category, categories_available=categories(conn), top=[row(r) for r in rows[:10]], flop=[row(r) for r in rows[::-1][:10]], sold_products=len(rows),
                pareto=pareto(rows), unsold=dict(days=days, count=len(unsold), items=[dict(id=r["id"], name=r["name"], category=r["category"], stock=r["stock"]) for r in unsold[:15]]),
                risers=sorted((m for m in movers if m["delta"] > 0), key=lambda m: -m["delta"])[:5], fallers=sorted((m for m in movers if m["delta"] < 0), key=lambda m: m["delta"])[:5],
                categories=cats, promos=promos, notes=["Marge brute : indisponible tant que le prix de revient n'est pas saisi sur les produits."])


# ----------------------------------------------------------------------------- clients
def _buckets(start, end, granularity):
    """Étiquettes ISO continues des seaux (mêmes règles que analytics.bucketize) et fonction jour -> étiquette."""
    labels, seen = [], set()
    for i in range((end - start).days + 1):
        label = max(analytics.bucket_start(start + timedelta(days=i), granularity), start).isoformat()
        if label not in seen:
            seen.add(label); labels.append(label)
    return labels, (lambda day: max(analytics.bucket_start(day, granularity), start).isoformat())


def recency_score(days_since):
    return 5 if days_since <= 14 else 4 if days_since <= 30 else 3 if days_since <= 60 else 2 if days_since <= 120 else 1


def frequency_score(orders):
    return 1 if orders <= 1 else 2 if orders == 2 else 3 if orders == 3 else 4 if orders <= 5 else 5


def rfm_segment(r, f):
    """Segment d'un client d'après ses scores de récence (1 à 5) et de fréquence (1 à 5)."""
    if r >= 4 and f >= 4:
        return "Champions"
    if r >= 3 and f >= 3:
        return "Fidèles"
    if r >= 4 and f <= 2:
        return "Prometteurs"
    if r <= 2 and f >= 3:
        return "À risque"
    if r <= 2 and f <= 2:
        return "Dormants"
    return "Autres"


def cohorts(conn, end, months=12, columns=6):
    """Rétention par mois d'inscription : part de la cohorte ayant passé une commande valide M0, M+1 … M+5 (None = mois pas encore écoulé)."""
    first = (end.replace(day=1) - timedelta(days=1)).replace(day=1)
    keys = []
    cur = end.replace(day=1)
    for _ in range(months):
        keys.append(cur.strftime("%Y-%m"))
        cur = (cur - timedelta(days=1)).replace(day=1)
    keys.reverse()
    sizes = {r[0]: r[1] for r in conn.execute("SELECT strftime('%Y-%m', created_at), COUNT(*) FROM users WHERE is_admin = 0 AND strftime('%Y-%m', created_at) >= ? GROUP BY 1", (keys[0],))}
    active = {}
    for r in conn.execute("""SELECT strftime('%Y-%m', u.created_at) AS c, strftime('%Y-%m', o.created_at) AS m, COUNT(DISTINCT o.user_id) AS n
                             FROM users u JOIN orders o ON o.user_id = u.id WHERE """ + VALID + """ AND u.is_admin = 0 AND strftime('%Y-%m', u.created_at) >= ?
                             GROUP BY c, m""", (keys[0],)):
        active[(r["c"], r["m"])] = r["n"]
    index = {k: i for i, k in enumerate(keys)}
    rows = []
    for k in keys:
        size = sizes.get(k, 0)
        cells = []
        for j in range(columns):
            if index[k] + j >= len(keys):
                cells.append(None)
            else:
                cells.append(round(active.get((k, keys[index[k] + j]), 0) / size * 100, 1) if size else None)
        rows.append(dict(cohort=k, size=size, cells=cells))
    return dict(columns=["M0"] + ["M+%d" % j for j in range(1, columns)], rows=rows)


def clients_section(conn, days, compare, granularity, end=None):
    start, end = _window(days, end)
    s_iso, e_iso = start.isoformat(), end.isoformat()
    first = {r[0]: r[1] for r in conn.execute("SELECT o.user_id, MIN(date(o.created_at)) FROM orders o WHERE " + VALID + " GROUP BY o.user_id")}
    labels, label_of = _buckets(start, end, granularity)
    new, ret = {k: set() for k in labels}, {k: set() for k in labels}
    for r in conn.execute("SELECT DISTINCT o.user_id, date(o.created_at) AS d FROM orders o WHERE " + VALID + " AND date(o.created_at) BETWEEN ? AND ?", (s_iso, e_iso)):
        day = analytics.date.fromisoformat(r["d"])
        (new if label_of(analytics.date.fromisoformat(first[r["user_id"]])) == label_of(day) else ret)[label_of(day)].add(r["user_id"])
    stats = conn.execute("""SELECT o.user_id, COUNT(*) AS n, SUM(o.total) AS rev, MAX(date(o.created_at)) AS last FROM orders o
                            WHERE """ + VALID + " AND date(o.created_at) <= ? GROUP BY o.user_id", (e_iso,)).fetchall()
    buyers = len(stats)
    repeat = sum(1 for r in stats if r["n"] >= 2)
    total_rev = sum(r["rev"] for r in stats)
    matrix, seg = [[0] * 5 for _ in range(5)], {k: [0, 0.0] for k in RFM_SEGMENTS}
    for r in stats:
        rs, fs = recency_score((end - analytics.date.fromisoformat(r["last"])).days), frequency_score(r["n"])
        matrix[rs - 1][fs - 1] += 1
        k = rfm_segment(rs, fs)
        seg[k][0] += 1; seg[k][1] += r["rev"]
    active = one(conn, "SELECT COUNT(DISTINCT o.user_id) FROM orders o WHERE " + VALID + " AND date(o.created_at) BETWEEN ? AND ?", s_iso, e_iso)
    signups = one(conn, "SELECT COUNT(*) FROM users WHERE is_admin = 0 AND date(created_at) BETWEEN ? AND ?", s_iso, e_iso)
    clv = total_rev / buyers if buyers else None
    top = [dict(id=r["id"], name=r["name"], orders=r["n"], revenue=round(r["rev"], 2)) for r in conn.execute(
        """SELECT u.id, u.name, COUNT(*) AS n, SUM(o.total) AS rev FROM orders o JOIN users u ON u.id = o.user_id WHERE """ + VALID +
        " AND date(o.created_at) BETWEEN ? AND ? GROUP BY u.id ORDER BY rev DESC LIMIT 10", (s_iso, e_iso))]
    kpis = [dict(key="active", label="Clients actifs", display=analytics.fmt_int(active), help="Clients ayant passé au moins une commande valide sur la période."),
            dict(key="signups", label="Nouveaux comptes", display=analytics.fmt_int(signups), help="Comptes clients créés sur la période."),
            dict(key="repurchase", label="Taux de rachat", display=analytics.fmt_pct(repeat / buyers * 100) if buyers else "—",
                 help="Clients ayant au moins 2 commandes valides ÷ clients ayant au moins 1 commande valide (toute l'histoire jusqu'à la fin de la période)."),
            dict(key="clv", label="Valeur client moyenne", display=analytics.fmt_mad(clv) if clv is not None else "—",
                 help="Chiffre d'affaires cumulé ÷ clients ayant commandé (historique observé, pas une prévision)."),
            dict(key="orders_per_customer", label="Commandes par client", display=("%.2f" % (sum(r["n"] for r in stats) / buyers)).replace(".", ",") if buyers else "—",
                 help="Commandes valides ÷ clients ayant commandé (historique).")]
    return dict(kpis=kpis, granularity=granularity,
                new_vs_returning=dict(labels=labels, new=[len(new[k]) for k in labels], returning=[len(ret[k]) for k in labels]),
                rfm=dict(matrix=matrix, segments=[dict(label=k, customers=seg[k][0], revenue=round(seg[k][1], 2), share=round(seg[k][1] / total_rev * 100, 1) if total_rev else 0) for k in RFM_SEGMENTS],
                         method="Récence : ≤14 j = 5, ≤30 = 4, ≤60 = 3, ≤120 = 2, sinon 1. Fréquence : 1 commande = 1, 2 = 2, 3 = 3, 4-5 = 4, 6+ = 5. Lignes = récence, colonnes = fréquence."),
                cohorts=cohorts(conn, end), top_customers=top)


# ----------------------------------------------------------------------------- géographie et paiements
PAYMENT_LABELS = {"card": "Carte bancaire", "cod": "Paiement à la livraison"}
DELIVERY_LABELS = {"standard": "Standard", "express": "Express"}


def geo_section(conn, days, compare, end=None):
    start, end = _window(days, end)
    p = (start.isoformat(), end.isoformat())
    where = " FROM orders o WHERE " + VALID + " AND date(o.created_at) BETWEEN ? AND ?"
    total_orders = one(conn, "SELECT COUNT(*)" + where, *p)
    total_rev = one(conn, "SELECT COALESCE(SUM(o.total), 0)" + where, *p)
    cities = [dict(label=r["label"], orders=r["n"], revenue=round(r["rev"], 2), share=round(r["rev"] / total_rev * 100, 1) if total_rev else 0) for r in conn.execute(
        "SELECT COALESCE(NULLIF(TRIM(o.city), ''), 'Non renseignée') AS label, COUNT(*) AS n, SUM(o.total) AS rev" + where + " GROUP BY label ORDER BY rev DESC LIMIT 10", p)]
    payments = [dict(key=r["k"], label=PAYMENT_LABELS.get(r["k"], r["k"]), orders=r["n"], revenue=round(r["rev"], 2), share=round(r["n"] / total_orders * 100, 1)) for r in conn.execute(
        "SELECT o.payment_method AS k, COUNT(*) AS n, SUM(o.total) AS rev" + where + " GROUP BY o.payment_method ORDER BY n DESC", p)]
    delivery = []
    for r in conn.execute("SELECT o.delivery AS k, COUNT(*) AS n, SUM(o.total) AS rev, AVG(CASE WHEN o.delivered_at IS NOT NULL THEN julianday(o.delivered_at) - julianday(o.created_at) END) AS delay,"
                          " COUNT(o.delivered_at) AS delivered" + where + " GROUP BY o.delivery ORDER BY n DESC", p):
        delivery.append(dict(key=r["k"], label=DELIVERY_LABELS.get(r["k"], r["k"]), orders=r["n"], revenue=round(r["rev"], 2), share=round(r["n"] / total_orders * 100, 1),
                             avg_delay_days=round(r["delay"], 1) if r["delay"] is not None else None, delivered=r["delivered"]))
    return dict(total_orders=total_orders, total_revenue=round(total_rev, 2), cities=cities, payments=payments, delivery=delivery,
                notes=["Carte du Maroc : non incluse ; les villes sont classées par chiffre d'affaires."])


# ----------------------------------------------------------------------------- opérations
CHAIN = ("Confirmée", "Préparée", "Expédiée", "Livrée")


def ops_section(conn, days, compare, granularity, end=None):
    start, end = _window(days, end)
    p = (start.isoformat(), end.isoformat())
    steps = []
    for a, b in zip(CHAIN, CHAIN[1:]):
        r = conn.execute("""SELECT AVG((julianday(h2.created_at) - julianday(h1.created_at)) * 24) AS hours, COUNT(*) AS n
                            FROM order_history h1 JOIN order_history h2 ON h2.order_id = h1.order_id AND h2.status = ? AND h2.created_at >= h1.created_at
                            JOIN orders o ON o.id = h1.order_id WHERE h1.status = ? AND date(o.created_at) BETWEEN ? AND ?""", (b, a) + p).fetchone()
        steps.append(dict(label="%s puis %s" % (a, b), hours=round(r["hours"], 1) if r["hours"] is not None else None, n=r["n"]))
    delivered = conn.execute("""SELECT o.delivery, julianday(o.delivered_at) - julianday(o.created_at) AS d FROM orders o
                                WHERE o.delivered_at IS NOT NULL AND o.status = 'Livrée' AND date(o.created_at) BETWEEN ? AND ?""", p).fetchall()
    edges = (1, 2, 3, 4, 5, 7)
    names = ["≤ 1 j", "≤ 2 j", "≤ 3 j", "≤ 4 j", "≤ 5 j", "≤ 7 j", "> 7 j"]
    counts = [0] * 7
    on_time = {k: [0, 0] for k in DELIVERY_TARGET}
    for r in delivered:
        counts[next((i for i, e in enumerate(edges) if r["d"] <= e), 6)] += 1
        t = on_time.setdefault(r["delivery"], [0, 0])
        t[1] += 1
        t[0] += r["d"] <= DELIVERY_TARGET.get(r["delivery"], 5)
    labels, label_of = _buckets(start, end, granularity)
    allo, bad = {k: 0 for k in labels}, {k: 0 for k in labels}
    for r in conn.execute("SELECT date(created_at) AS d, COUNT(*) AS n, SUM(status IN " + analytics.BAD_STATUSES + ") AS b FROM orders WHERE date(created_at) BETWEEN ? AND ? GROUP BY d", p):
        k = label_of(analytics.date.fromisoformat(r["d"]))
        allo[k] += r["n"]; bad[k] += r["b"] or 0
    blocked = []
    for status, limit in BLOCKED_AFTER.items():
        for r in conn.execute("""SELECT o.id, u.name, o.status, julianday(?) - julianday(o.created_at) AS age FROM orders o JOIN users u ON u.id = o.user_id
                                 WHERE o.status = ? AND julianday(?) - julianday(o.created_at) > ?""", (end.isoformat() + " 23:59:59", status, end.isoformat() + " 23:59:59", limit)):
            blocked.append(dict(id=r["id"], ref="VIS-%05d" % r["id"], name=r["name"], status=r["status"], age_days=int(r["age"])))
    blocked.sort(key=lambda b: -b["age_days"])
    cancel = analytics.cancellations(conn, start.isoformat())
    delivered_n = len(delivered)
    on_time_n = sum(v[0] for v in on_time.values())
    return dict(
        lifecycle=dict(steps=steps), delivery_time=dict(labels=names, counts=counts, n=delivered_n, avg_days=round(sum(r["d"] for r in delivered) / delivered_n, 1) if delivered_n else None),
        on_time=dict(rate=round(on_time_n / delivered_n * 100, 1) if delivered_n else None, delivered=delivered_n, targets=DELIVERY_TARGET,
                     note="Objectifs internes par défaut : standard %d j, express %d j (à ajuster dans analytics_deep.DELIVERY_TARGET)." % (DELIVERY_TARGET["standard"], DELIVERY_TARGET["express"])),
        cancellations=dict(labels=labels, rate=[round(bad[k] / allo[k] * 100, 1) if allo[k] else None for k in labels], orders=[allo[k] for k in labels],
                           total=cancel["total"], cancelled=cancel["cancelled"], returned=cancel["returned"], reasons=[dict(reason=r["reason"], n=r["n"]) for r in cancel["reasons"]]),
        blocked=dict(count=len(blocked), items=blocked[:10], rules={k: v for k, v in BLOCKED_AFTER.items()}), granularity=granularity)


# ----------------------------------------------------------------------------- point d'entrée
def section_data(conn, section, days=30, compare="none", granularity="day", category=None, end=None):
    """Données d'une section. ValueError si un paramètre est invalide (l'API répond alors 400)."""
    if section not in SECTIONS or int(days) not in analytics.RANGES or compare not in analytics.COMPARE_MODES or granularity not in analytics.GRANULARITIES:
        raise ValueError("paramètre invalide")
    days = int(days)
    if section == "sales-detail":
        return sales_detail(conn, days, compare, granularity, end)
    if section == "products":
        return products_section(conn, days, compare, category or None, end)
    if section == "clients":
        return clients_section(conn, days, compare, granularity, end)
    if section == "geo":
        return geo_section(conn, days, compare, end)
    return ops_section(conn, days, compare, granularity, end)
