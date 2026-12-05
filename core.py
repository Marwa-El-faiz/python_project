"""Éléments transverses : journal, filtres Jinja, jeton CSRF, variables de template, pages d'erreur."""
import logging
import os
import secrets
import time
from logging.handlers import RotatingFileHandler

from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for

import settings
from blueprints.auth import admin_role, current_user
from config import CATEGORIES, MAX_MB
from db import discount_pct, get_db


def setup_logging(flask_app, log_dir):
    """Journal dans logs/vistora.log (rotation : 5 fichiers de 200 Ko maximum). Les erreurs 500 y laissent leur trace."""
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.join(log_dir, "vistora.log")
    if any(getattr(h, "baseFilename", None) == os.path.abspath(path) for h in flask_app.logger.handlers):
        return path                                   # déjà configuré (rechargement)
    handler = RotatingFileHandler(path, maxBytes=200_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
    flask_app.logger.addHandler(handler)
    flask_app.logger.setLevel(logging.INFO)
    return path


def register_core(app):
    # ------------------------------------------------------------- filtres de template
    @app.template_filter("mad")
    def mad(value):
        value = float(value)
        txt = f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"
        return txt.replace(",", " ").replace(".", ",") + " MAD"

    @app.template_filter("product_image")
    def product_image(p):
        return url_for("catalog.dataset_file", filename=p["image_path"].split("dataset/", 1)[-1])

    @app.template_filter("badge")
    def badge(p):
        pct = discount_pct(p)
        if pct:
            return "−%d %%" % pct
        return p["badge"] or ""

    @app.template_filter("fr_date")
    def fr_date(value):
        """'2026-11-25 14:05:00' (UTC) -> '25/11/2026 à 14:05'."""
        d, _, t = (value or "").partition(" ")
        y, m, j = (d.split("-") + ["", "", ""])[:3]
        return "%s/%s/%s à %s" % (j, m, y, t[:5])

    @app.template_filter("fr_rating")
    def fr_rating(value):
        return ("%.1f" % value).replace(".", ",")

    app.jinja_env.globals["discount_pct"] = discount_pct

    @app.template_global("page_url")
    def page_url(n):
        """URL de la page n de la liste courante (garde le mot cherché et les autres paramètres)."""
        args = request.args.to_dict()
        args["page"] = n
        return url_for(request.endpoint, **{**(request.view_args or {}), **args})

    # ------------------------------------------------------------- CSRF
    @app.before_request
    def csrf_protect():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        if request.method == "POST":
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not sent or not secrets.compare_digest(sent, session["csrf"]):
                abort(400, "Formulaire expiré, rechargez la page.")

    # ------------------------------------------------------------- v3 : un compte administrateur reste dans son espace
    PASSIVE_ENDPOINTS = {"admin.api_badges"}
    SHOP_VIEW = {"static", "catalog.home", "catalog.category", "catalog.brand", "catalog.product", "catalog.dataset_file",
                 "catalog.compare", "catalog.compare_toggle", "catalog.compare_clear", "search.search", "search.suggest",
                 "auth.login", "auth.logout", "pages.aide", "pages.conditions", "pages.confidentialite", "pages.contact",
                 "pages.livraison", "pages.mentions", "pages.retours", "pages.robots", "pages.sitemap"}

    @app.before_request
    def admin_guard():
        """Administrateur : espace /admin + boutique en LECTURE SEULE (pas de panier, commande, favoris, avis, compte client).
        Déconnexion automatique après `session_minutes` d'inactivité."""
        user = current_user()
        if not user or not user["is_admin"] or request.endpoint is None or request.endpoint == "static":
            return None
        now, last = time.time(), session.get("last_seen")
        minutes = settings.load(get_db())["session_minutes"]
        if last and now - last > minutes * 60:
            session.clear()
            if request.path.startswith("/admin/api/"):                  # appel du menu (fetch) : réponse JSON, pas de redirection HTML
                return jsonify(ok=False, error="Session expirée : reconnectez-vous."), 401
            flash("Session expirée après %d minutes d'inactivité : reconnectez-vous." % minutes, "error")
            return redirect(url_for("auth.login", next=url_for("admin.dashboard")))
        if request.endpoint not in PASSIVE_ENDPOINTS:             # le rafraîchissement automatique des badges ne compte pas comme une activité
            session["last_seen"] = now
        if request.endpoint.startswith("admin.") or request.endpoint in SHOP_VIEW:
            return None
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(error="Les comptes administrateurs n'ont pas accès aux fonctions client."), 403
        flash("Les comptes administrateurs n'ont pas accès aux fonctions client (panier, commandes, favoris, avis). "
              "Utilisez un compte client pour tester la boutique.", "error")
        return redirect(url_for("admin.dashboard"))

    # ------------------------------------------------------------- variables disponibles dans tous les templates
    @app.context_processor
    def inject_globals():
        user = current_user()
        cart_count, fav_ids = 0, set()
        db = get_db()
        if user and not user["is_admin"]:
            cart_count = db.execute("SELECT COALESCE(SUM(quantity),0) FROM cart_items WHERE user_id = ?",
                                    (user["id"],)).fetchone()[0]
            fav_ids = {r[0] for r in db.execute("SELECT product_id FROM favorites WHERE user_id = ?", (user["id"],))}
        return dict(user=user, cart_count=cart_count, fav_ids=fav_ids, CATEGORIES=CATEGORIES,
                    csrf_token=session.get("csrf", ""), MAX_MB=MAX_MB, FREE_SHIPPING=settings.load(db)["free_shipping"], admin_role=admin_role(user),
                    compare_count=len(session.get("compare", [])))   # B13

    # ------------------------------------------------------------- erreurs
    @app.errorhandler(413)
    def too_large(_e):
        flash("Image trop lourde : %d Mo maximum." % MAX_MB, "error")
        return redirect(url_for("catalog.home"))

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403, message=getattr(e, "description", "Accès refusé.")), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="Cette page est introuvable."), 404

    @app.errorhandler(500)
    def server_error(_e):
        # Flask a déjà journalisé l'exception complète (logs/vistora.log) : rien de technique pour l'utilisateur
        return render_template("error.html", code=500,
                               message="Une erreur est survenue de notre côté. Réessayez dans un instant."), 500

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, message=getattr(e, "description", "Requête invalide.")), 400
