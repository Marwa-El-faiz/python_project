"""API JSON de l'administration : badges du menu et recherche globale (palette Ctrl+K).

Réponses uniformes : {"ok": true, "data": ..., "generated_at": "..."} ou {"ok": false, "error": "..."} avec le bon code HTTP,
toujours `Cache-Control: no-store`. Tout est derrière @admin_required (visiteur -> connexion, client -> 403).
"""
import re
import time
from datetime import datetime, timezone

from flask import Response, current_app, jsonify, request, stream_with_context, url_for

import analytics
import analytics_deep
import exports
import settings
from blueprints.admin import bp
from blueprints.admin_nav import build_nav, search_pages
from blueprints.auth import admin_required, admin_role, current_user
from db import audit, get_db

TTL = 30                       # secondes : durée de vie du cache des compteurs du menu
SEARCH_LIMIT = 90              # requêtes de recherche par minute et par administrateur
MAX_QUERY = 60
_CACHE = {"at": 0.0, "key": None, "data": None}
_HITS = {}


def api_ok(data):
    resp = jsonify(ok=True, data=data, generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


def api_fail(message, status):
    resp = jsonify(ok=False, error=message)
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    return resp


def rate_limited(key, limit, window=60):
    """Limiteur en mémoire (un seul processus) : True si `key` a déjà fait `limit` appels dans la dernière fenêtre."""
    now = time.monotonic()
    hits = [t for t in _HITS.get(key, []) if now - t < window]
    if len(hits) >= limit:
        _HITS[key] = hits
        return True
    hits.append(now)
    _HITS[key] = hits
    return False


def get_badges(db):
    """Compteurs du menu, mis en cache ~30 s (le cache est vidé à chaque écriture de l'administration, voir after_request)."""
    low = settings.load(db)["low_stock"]
    key, now = (current_app.config["DB_PATH"], low), time.monotonic()
    if _CACHE["data"] is not None and _CACHE["key"] == key and now - _CACHE["at"] < TTL:
        return _CACHE["data"]
    _CACHE.update(at=now, key=key, data=analytics.badge_counts(db, low))
    return _CACHE["data"]


@bp.after_request
def invalidate_badges(response):
    if request.method == "POST":
        _CACHE["data"] = None
    return response


@bp.context_processor
def inject_nav():
    """Menu latéral (selon le rôle), page courante pour le fil d'Ariane et compteurs initiaux : disponibles dans tous les gabarits admin."""
    role = admin_role(current_user())
    if not role:
        return {}
    badges = get_badges(get_db())
    groups, current = build_nav(role, request.endpoint, request.args, badges, url_for)
    return {"nav_groups": groups, "nav_current": current, "nav_badges": badges}


@bp.route("/api/badges")
@admin_required
def api_badges():
    return api_ok(get_badges(get_db()))


def like_pattern(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def mad(value):
    value = float(value)
    txt = "{:,.0f}".format(value) if value == int(value) else "{:,.2f}".format(value)
    return txt.replace(",", "\u00a0").replace(".", ",") + "\u00a0MAD"


def strict_int(name, default, low, high):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    if not re.fullmatch(r"\d{1,4}", raw) or not low <= int(raw) <= high:
        raise ValueError(name)
    return int(raw)


@bp.route("/api/search")
@admin_required
def api_search():
    """Recherche globale groupée : pages, commandes (VIS-00012, #12, nom ou e-mail du client), produits, clients.
    Paramètres : q (≤ 60 caractères), page (1-50), limit (1-8, par groupe). Moins de 2 caractères : seulement les pages."""
    user = current_user()
    if rate_limited("search:" + user["email"], SEARCH_LIMIT):
        return api_fail("Trop de recherches : patientez quelques secondes.", 429)
    q = request.args.get("q", "").strip()
    if len(q) > MAX_QUERY:
        return api_fail("Recherche trop longue (%d caractères maximum)." % MAX_QUERY, 400)
    try:
        page, limit = strict_int("page", 1, 1, 50), strict_int("limit", 5, 1, 8)
    except ValueError as err:
        return api_fail("Paramètre « %s » invalide." % err, 400)
    offset, db, groups = (page - 1) * limit, get_db(), []

    def add(key, label, items):
        if items:
            groups.append({"key": key, "label": label, "items": items[:limit], "has_more": len(items) > limit})

    pages = search_pages(admin_role(user), q)[offset:offset + limit + 1]
    add("pages", "Pages", [{"title": it["label"], "subtitle": gl, "url": url_for(it["endpoint"], **it["params"])} for gl, it in pages])
    if len(q) >= 2:
        like, num = like_pattern(q), re.fullmatch(r"(?:vis[-\s]?|#)?0*(\d{1,9})", q, re.I)
        oid = int(num.group(1)) if num else -1
        add("orders", "Commandes", [
            {"title": "VIS-%05d" % r["id"], "subtitle": "%s · %s · %s" % (r["name"], r["status"], mad(r["total"])), "url": url_for("admin.order_detail", oid=r["id"])}
            for r in db.execute("""SELECT o.id, o.total, o.status, u.name FROM orders o JOIN users u ON u.id = o.user_id
                                   WHERE o.id = ? OR u.name LIKE ? ESCAPE '\\' OR u.email LIKE ? ESCAPE '\\' ORDER BY o.id DESC LIMIT ? OFFSET ?""",
                                (oid, like, like, limit + 1, offset))])
        add("products", "Produits", [
            {"title": r["name"], "subtitle": " · ".join([r["category"] or "Sans catégorie", mad(r["price"]), "stock %d" % r["stock"]] + ([] if r["active"] else ["archivé"])),
             "url": url_for("admin.product_edit", pid=r["id"])}
            for r in db.execute("""SELECT id, name, category, price, stock, active FROM products
                                   WHERE name LIKE ? ESCAPE '\\' OR brand LIKE ? ESCAPE '\\' OR id = ? ORDER BY id DESC LIMIT ? OFFSET ?""",
                                (like, like, int(q) if q.isdigit() else -1, limit + 1, offset))])
        add("customers", "Clients", [
            {"title": r["name"], "subtitle": r["email"], "url": url_for("admin.customer", uid=r["id"])}
            for r in db.execute("""SELECT id, name, email FROM users WHERE is_admin = 0 AND (name LIKE ? ESCAPE '\\' OR email LIKE ? ESCAPE '\\')
                                   ORDER BY id DESC LIMIT ? OFFSET ?""", (like, like, limit + 1, offset))])
    return api_ok({"query": q, "page": page, "groups": groups})


# ----------------------------------------------------------------------------- courbes : GET /admin/api/analytics/<section>
ANALYTICS_LIMIT = 120          # requêtes par minute et par administrateur
ANALYTICS_SECTIONS = ("sales",) + analytics_deep.SECTIONS


def choice_param(name, allowed, default):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    if raw not in allowed:
        raise ValueError(name)
    return raw


@bp.context_processor
def inject_analytics_filters():
    """`analytics_categories()` : liste des catégories du filtre de la page Analytique (appelée seulement par cette page)."""
    return {"analytics_categories": lambda: analytics_deep.categories(get_db())}


@bp.route("/api/analytics/<section>")
@admin_required
def api_analytics(section):
    """Données des graphiques. « sales » -> {"trend": ...} (courbe légère du tableau de bord : analytics.sales_trend) ; « sales-detail », « products »,
    « clients », « geo », « ops » -> sections de la page Analytique (analytics_deep.section_data ; schéma dans docs/ADMIN_API.md).
    Paramètres : range (7|30|90|365, défaut 30), compare (none|prev|year), granularity (day|week|month), category (onglet Produits, nom exact). Autre valeur -> 400."""
    if section not in ANALYTICS_SECTIONS:
        return api_fail("Section inconnue.", 404)
    if rate_limited("analytics:" + current_user()["email"], ANALYTICS_LIMIT):
        return api_fail("Trop de requêtes : patientez quelques secondes.", 429)
    try:
        days = int(choice_param("range", [str(r) for r in analytics.RANGES], "30"))
        compare = choice_param("compare", analytics.COMPARE_MODES, "none")
        granularity = choice_param("granularity", analytics.GRANULARITIES, "day")
        category = (request.args.get("category") or "").strip()[:60] or None
    except ValueError as err:
        return api_fail("Paramètre « %s » invalide." % err, 400)
    db = get_db()
    if section == "sales":
        return api_ok({"trend": analytics.sales_trend(db, days, granularity, compare)})
    try:
        return api_ok(analytics_deep.section_data(db, section, days, compare, granularity, category))
    except ValueError:
        return api_fail("Paramètre « category » invalide.", 400)


# ----------------------------------------------------------------------------- tableau de bord : GET /admin/api/dashboard
STATUS_COLORS = 6                  # nombre de teintes data-viz (--viz-1 … --viz-6) réutilisées en boucle
DASHBOARD_LIMIT = 90               # requêtes par minute et par administrateur (rafraîchissement auto : 1/min)


def dashboard_payload(db, days, compare):
    """Tout ce que montre le tableau de bord pour une période : indicateurs, statuts, meilleurs produits, alertes, dernières commandes.
    Utilisé tel quel par la page (rendu serveur initial) et par l'API (actualisation sans rechargement)."""
    data = analytics.dashboard_data(db, days, compare)
    start, end = data["range"]["from"], data["range"]["to"]
    data["statuses"] = [{"status": s, "count": n, "url": url_for("admin.orders", status=s)} for s, n in analytics.status_counts_period(db, start, end)]
    data["top"] = [{"name": r["name"], "qty": r["qty"], "revenue": analytics.fmt_mad(r["revenue"]), "url": url_for("admin.product_edit", pid=r["id"])}
                   for r in analytics.top_products(db, start, 5)]
    data["alerts"] = [{"key": key, "count": n, "text": text, "url": url_for(endpoint, **params), "priority": "high" if key in ("returns", "out") else "normal"}
                      for key, n, text, endpoint, params in analytics.alerts(db, settings.load(db)["low_stock"])]
    data["recent"] = analytics.recent_orders(db, 8)
    for o in data["recent"]:
        o["url"] = url_for("admin.order_detail", oid=o["id"])
    return data


@bp.route("/api/dashboard")
@admin_required
def api_dashboard():
    """Paramètres : range (1|7|30|90|365, défaut 30), compare (none|prev|year, défaut none). Toute autre valeur -> 400."""
    if rate_limited("dashboard:" + current_user()["email"], DASHBOARD_LIMIT):
        return api_fail("Trop de requêtes : patientez quelques secondes.", 429)
    try:
        days = int(choice_param("range", [str(r) for r in analytics.DASH_RANGES], "30"))
        compare = choice_param("compare", analytics.COMPARE_MODES, "none")
    except ValueError as err:
        return api_fail("Paramètre « %s » invalide." % err, 400)
    return api_ok(dashboard_payload(get_db(), days, compare))


# ----------------------------------------------------------------------------- recherche par image : GET /admin/api/image-search
IMAGE_SEARCH_LIMIT = 90            # requêtes par minute et par administrateur (rafraîchissement auto : 1/min)


def image_search_payload(db, days, compare):
    """Données de la page « Recherche par image » pour une période (analytics.image_search_data + liens + réglage du seuil actuel).
    Utilisé tel quel par la page (rendu serveur initial) et par l'API (actualisation sans rechargement)."""
    cfg = current_app.config
    conf = settings.load(db, {"threshold_mode": cfg.get("THRESHOLD_MODE", "absolute"), "min_score": cfg.get("MIN_SCORE", 0.5),
                              "relative_ratio": cfg.get("RELATIVE_RATIO", 0.8)})
    data = analytics.image_search_data(db, days, compare, threshold={"mode": conf["threshold_mode"], "min_score": float(conf["min_score"]),
                                                                       "ratio": float(conf["relative_ratio"])})
    for key in ("found", "bad"):
        for item in data[key]:
            item["url"] = url_for("admin.product_edit", pid=item["id"])
    return data


@bp.route("/api/image-search")
@admin_required
def api_image_search():
    """Paramètres : range (7|30|90|365, défaut 30), compare (none|prev|year, défaut none). Toute autre valeur -> 400. Schéma : docs/ADMIN_API.md."""
    if rate_limited("image-search:" + current_user()["email"], IMAGE_SEARCH_LIMIT):
        return api_fail("Trop de requêtes : patientez quelques secondes.", 429)
    try:
        days = int(choice_param("range", [str(r) for r in analytics.SEARCH_RANGES], "30"))
        compare = choice_param("compare", analytics.COMPARE_MODES, "none")
    except ValueError as err:
        return api_fail("Paramètre « %s » invalide." % err, 400)
    return api_ok(image_search_payload(get_db(), days, compare))


# ----------------------------------------------------------------------------- exports : GET /admin/api/export/<dataset>
EXPORT_LIMIT = 30                  # exports par minute et par administrateur
EXPORT_RANGES = ("0", "1", "7", "30", "90", "365")      # 0 = depuis toujours


@bp.context_processor
def inject_export():
    """`xlsx_available` : le menu d'export n'affiche XLSX que si openpyxl est installé (facultatif)."""
    return {"xlsx_available": exports.xlsx_available()}


@bp.route("/api/export/<dataset>")
@admin_required
def api_export(dataset):
    """Télécharge un jeu de données : format csv (flux, UTF-8 avec BOM) ou xlsx (si openpyxl), période `range` (0|1|7|30|90|365, défaut 30).
    Chaque export est inscrit au journal d'activité. Erreurs : JSON (400 paramètre, 404 jeu inconnu, 429 débit, 501 XLSX indisponible)."""
    spec = exports.DATASETS.get(dataset)
    if spec is None:
        return api_fail("Jeu de données inconnu.", 404)
    user = current_user()
    if rate_limited("export:" + user["email"], EXPORT_LIMIT):
        return api_fail("Trop d’exports : patientez quelques secondes.", 429)
    try:
        fmt = choice_param("format", ("csv", "xlsx"), "csv")
        days = int(choice_param("range", EXPORT_RANGES, "30"))
    except ValueError as err:
        return api_fail("Paramètre « %s » invalide." % err, 400)
    if fmt == "xlsx" and not exports.xlsx_available():
        return api_fail("Le format XLSX nécessite le paquet facultatif openpyxl (pip install openpyxl).", 501)
    db = get_db()
    start, end = exports.period_of(db, days)
    audit(db, user["email"], "Export %s « %s » du %s au %s" % (fmt.upper(), spec["label"], start.strftime("%d/%m/%Y"), end.strftime("%d/%m/%Y")))
    db.commit()                                              # l'export est journalisé même si le téléchargement est interrompu
    name = exports.filename(spec["stem"], start, end, fmt)
    if fmt == "csv":
        sep = exports.separator(settings.load(db))

        def stream():
            # le flux est lu APRÈS la fin de la requête : on rouvre la base ici (la connexion de la requête est alors fermée)
            for chunk in exports.csv_stream(spec["headers"], spec["rows"](get_db(), days), sep):
                yield chunk.encode("utf-8")

        resp = Response(stream_with_context(stream()), mimetype="text/csv")
        resp.headers["Content-Type"] = "text/csv; charset=utf-8"
    else:
        resp = Response(exports.xlsx_bytes(spec["headers"], spec["rows"](db, days), spec["label"]), mimetype=exports.XLSX_MIME)
    resp.headers["Content-Disposition"] = 'attachment; filename="%s"' % name
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
