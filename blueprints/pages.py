"""Pages statiques et légales : aide, livraison, conditions, retours, mentions légales, confidentialité, contact ; robots.txt et sitemap.xml."""
import os
from xml.sax.saxutils import escape

from flask import Blueprint, Response, current_app, flash, redirect, render_template, request, url_for

from blueprints.auth import current_user
import settings
from config import CATEGORIES, shop_identity
from db import get_db

bp = Blueprint("pages", __name__)


@bp.route("/aide")
def aide():
    return render_template("pages/aide.html")


@bp.route("/livraison")
def livraison():
    conf = settings.load(get_db())
    return render_template("pages/livraison.html", FREE_SHIPPING=conf["free_shipping"], shipping_fee=conf["shipping_fee"],
                           express_fee=conf["express_fee"])


@bp.route("/conditions")
def conditions():
    return render_template("pages/conditions.html")


@bp.route("/retours")
def retours():
    return render_template("pages/retours.html")


@bp.route("/mentions-legales")
def mentions():
    return render_template("pages/mentions.html", shop=shop_identity(os.environ))


@bp.route("/confidentialite")
def confidentialite():
    return render_template("pages/confidentialite.html")


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    values, errors = {}, []
    if request.method == "POST":
        values = {k: request.form.get(k, "").strip() for k in ("name", "email", "subject", "message")}
        if len(values["name"]) < 2 or "@" not in values["email"] or len(values["subject"]) < 3 or len(values["message"]) < 10:
            errors.append("Renseignez votre nom, un e-mail valide, un sujet et un message d'au moins 10 caractères.")
        else:
            db = get_db()
            db.execute("INSERT INTO contact_messages (name, email, subject, message) VALUES (?,?,?,?)",
                       (values["name"][:80], values["email"][:120], values["subject"][:120], values["message"][:2000]))
            db.commit()
            flash("Merci, votre message a été transmis à l'équipe.", "ok")
            return redirect(url_for("pages.contact"))
    return render_template("pages/contact.html", values=values, errors=errors, shop=shop_identity(os.environ)), (400 if errors else 200)


@bp.route("/robots.txt")
def robots():
    return Response("User-agent: *\nDisallow: /admin/\nDisallow: /cart\nDisallow: /checkout\nDisallow: /orders\nDisallow: /account\n"
                    "Sitemap: %s\n" % url_for("pages.sitemap", _external=True), mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemap():
    urls = [url_for(e, _external=True) for e in ("catalog.home", "pages.aide", "pages.livraison", "pages.retours", "pages.mentions",
                                                  "pages.confidentialite", "pages.contact", "pages.conditions")]
    urls += [url_for("catalog.category", slug=c, _external=True) for c in CATEGORIES]
    urls += [url_for("catalog.product", pid=r[0], _external=True) for r in get_db().execute("SELECT id FROM products WHERE active = 1 ORDER BY id")]
    body = "".join("<url><loc>%s</loc></url>" % escape(u) for u in urls)
    return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % body,
                    mimetype="application/xml")
