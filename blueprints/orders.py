"""Tunnel de commande simulé en 3 étapes (adresse, livraison, paiement fictif), confirmation, « Mes commandes » et suivi."""
import re
import unicodedata

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from blueprints.auth import current_user, login_required
from blueprints.cart import cart_summary
from checkout import can_request_return, cancel_order, fix_cart, place_order, request_return, return_deadline
import settings
from config import DELIVERY, MA_CITIES, ORDER_STATUSES, PAYMENT_METHODS
from db import get_db

bp = Blueprint("orders", __name__)

STEPS = ["Adresse", "Livraison", "Paiement"]
PHONE = re.compile(r"^\+?[0-9 ]{8,16}$")
STATUS_TEXT = {"Confirmée": "Votre commande est enregistrée.", "Préparée": "Nous préparons vos articles.",
               "Expédiée": "Votre colis est en route.", "Livrée": "Votre colis a été remis.",
               "Annulée": "Commande annulée : le stock a été remis à disposition.",
               "Retour demandé": "Votre demande de retour est en cours d'examen.", "Retournée": "Retour accepté : commande retournée."}


def fold(text):
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower().strip()


CITY_BY_KEY = {fold(c): c for c in MA_CITIES}


def canonical_city(text):
    """« tetouan » -> « Tétouan » ; None si la ville n'est pas dans la liste."""
    return CITY_BY_KEY.get(fold(text))


def saved_addresses():
    return get_db().execute("SELECT * FROM addresses WHERE user_id = ? ORDER BY is_default DESC, id", (current_user()["id"],)).fetchall()


def state():
    return session.setdefault("checkout", {})


def cart_or_redirect(delivery="standard"):
    c = cart_summary(delivery)
    if not c["rows"]:
        flash("Votre panier est vide.", "error")
        return None, redirect(url_for("cart.cart"))
    return c, None


def render_step(step, c, **ctx):
    conf = settings.load(get_db())
    return render_template("checkout.html", step=step, steps=STEPS, c=c, delivery_info=DELIVERY,
                           express_fee=conf["express_fee"], standard_fee=conf["shipping_fee"], cities=MA_CITIES,
                           payment_methods=PAYMENT_METHODS, return_days=conf["return_days"], **ctx)


@bp.route("/checkout")
@login_required
def checkout():
    return redirect(url_for("orders.step_address"))


@bp.route("/checkout/address", methods=["GET", "POST"])
@login_required
def step_address():
    c, redirection = cart_or_redirect(state().get("delivery", "standard"))
    if redirection:
        return redirection
    values = state().get("address") or {"full_name": current_user()["name"], "address": "", "city": "", "phone": ""}
    book = saved_addresses()
    pick = request.args.get("saved", type=int)                       # « Utiliser cette adresse » : préremplit le formulaire
    if pick and request.method == "GET":
        chosen = next((a for a in book if a["id"] == pick), None)
        if chosen:
            values = {k: chosen[k] for k in ("full_name", "address", "city", "phone")}
    elif not state().get("address") and request.method == "GET" and book:
        values = {k: book[0][k] for k in ("full_name", "address", "city", "phone")}      # adresse par défaut
    errors = []
    if request.method == "POST":
        values = {k: request.form.get(k, "").strip()[:120] for k in ("full_name", "address", "city", "phone")}
        if len(values["full_name"]) < 2:
            errors.append("Indiquez votre nom complet.")
        if len(values["address"]) < 5:
            errors.append("Indiquez votre adresse (rue, numéro, quartier).")
        if len(values["city"]) < 2:
            errors.append("Indiquez votre ville.")
        elif not canonical_city(values["city"]):
            errors.append("Choisissez une ville de la liste.")
        else:
            values["city"] = canonical_city(values["city"])
        if not PHONE.match(values["phone"]):
            errors.append("Indiquez un numéro de téléphone valide (8 à 15 chiffres).")
        if not errors:
            state().update(address=values)
            session.modified = True
            if request.form.get("save_address") and not any(
                    all(a[k] == values[k] for k in values) for a in book):          # « Enregistrer cette adresse » (sans doublon)
                db = get_db()
                db.execute("INSERT INTO addresses (user_id, label, full_name, address, city, phone, is_default) VALUES (?,?,?,?,?,?,?)",
                           (current_user()["id"], "Domicile", values["full_name"], values["address"], values["city"], values["phone"],
                            0 if book else 1))
                db.commit()
            return redirect(url_for("orders.step_delivery"))
    return render_step(1, c, values=values, errors=errors, book=book), (400 if errors else 200)


@bp.route("/checkout/delivery", methods=["GET", "POST"])
@login_required
def step_delivery():
    if "address" not in state():
        return redirect(url_for("orders.step_address"))
    if request.method == "POST":
        choice = request.form.get("delivery")
        if choice in DELIVERY:
            state()["delivery"] = choice
            session.modified = True
            return redirect(url_for("orders.step_payment"))
        flash("Choisissez un mode de livraison.", "error")
    c, redirection = cart_or_redirect(state().get("delivery", "standard"))
    if redirection:
        return redirection
    return render_step(2, c, selected=state().get("delivery", "standard"), standard_cart=cart_summary("standard"))


@bp.route("/checkout/payment", methods=["GET", "POST"])
@login_required
def step_payment():
    st = state()
    if "address" not in st:
        return redirect(url_for("orders.step_address"))
    if "delivery" not in st:
        return redirect(url_for("orders.step_delivery"))
    c, redirection = cart_or_redirect(st["delivery"])
    if redirection:
        return redirection
    if request.method == "POST":
        method = request.form.get("payment_method", "card")
        if method not in PAYMENT_METHODS:
            flash("Choisissez un mode de paiement.", "error")
            return render_step(3, c, address=st["address"], method="card"), 400
        if not request.form.get("accept_terms"):
            flash("Acceptez les conditions de vente (dont le droit de rétractation) pour confirmer.", "error")
            return render_step(3, c, address=st["address"], method=method), 400
        db, uid = get_db(), current_user()["id"]
        order_id, problems = place_order(db, uid, st["address"], st["delivery"], session.get("promo"), method)
        if order_id:
            session.pop("checkout", None)
            session.pop("promo", None)
            return redirect(url_for("orders.confirmation", oid=order_id))
        if problems == "vide":
            flash("Votre panier est vide.", "error")
            return redirect(url_for("cart.cart"))
        fix_cart(db, uid, problems)                    # panier ramené au stock disponible, rien n'a été débité
        for p in problems:
            flash("« %s » n'est plus disponible en quantité suffisante (%s). Votre panier a été mis à jour, "
                  "aucune commande n'a été enregistrée." % (p["name"], "reste %d" % p["available"] if p["available"] else "épuisé"), "error")
        return redirect(url_for("cart.cart"))
    return render_step(3, c, address=st["address"], method="card")


# ----------------------------------------------------------------- commandes
def own_order(oid):
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (oid, current_user()["id"])).fetchone()
    if not order:
        abort(404)
    items = db.execute("""SELECT oi.quantity, oi.unit_price, p.id AS pid, p.name, p.brand, p.image_path, p.color, p.subcategory FROM order_items oi
                          JOIN products p ON p.id = oi.product_id WHERE oi.order_id = ? ORDER BY oi.id""", (oid,)).fetchall()
    return order, items


@bp.route("/orders")
@login_required
def orders():
    rows = get_db().execute("""SELECT o.*, (SELECT COALESCE(SUM(quantity), 0) FROM order_items WHERE order_id = o.id) AS n_items
                               FROM orders o WHERE o.user_id = ? ORDER BY o.id DESC""", (current_user()["id"],)).fetchall()
    return render_template("orders.html", orders=rows)


@bp.route("/orders/<int:oid>/confirmation")
@login_required
def confirmation(oid):
    order, items = own_order(oid)
    return render_template("confirmation.html", order=order, items=items, delivery_info=DELIVERY)


@bp.route("/orders/<int:oid>")
@login_required
def order_tracking(oid):
    order, items = own_order(oid)
    if order["status"] in ORDER_STATUSES:
        reached = ORDER_STATUSES.index(order["status"])
    else:                                              # annulée / retour : le parcours normal est « figé » à la dernière étape atteinte
        reached = len(ORDER_STATUSES) - 1 if order["delivered_at"] else 0
    days = settings.load(get_db())["return_days"]
    can_return, why = can_request_return(order, days=days)
    deadline = return_deadline(order, days)
    return render_template("order.html", order=order, items=items, statuses=ORDER_STATUSES, reached=reached,
                           status_text=STATUS_TEXT, delivery_info=DELIVERY, payment_methods=PAYMENT_METHODS, can_return=can_return,
                           return_why=why, deadline=deadline.strftime("%Y-%m-%d %H:%M:%S") if deadline else "", return_days=days, can_cancel=order["status"] == "Confirmée")


@bp.route("/orders/<int:oid>/cancel", methods=["POST"])
@login_required
def order_cancel(oid):
    own_order(oid)
    ok, message = cancel_order(get_db(), oid, current_user()["id"])
    flash(message, "ok" if ok else "error")
    return redirect(url_for("orders.order_tracking", oid=oid))


@bp.route("/orders/<int:oid>/return", methods=["POST"])
@login_required
def order_return(oid):
    own_order(oid)
    ok, message = request_return(get_db(), oid, current_user()["id"], request.form.get("reason"))
    flash(message, "ok" if ok else "error")
    return redirect(url_for("orders.order_tracking", oid=oid))


@bp.route("/orders/<int:oid>/invoice")
@login_required
def invoice(oid):
    """Reçu imprimable (Ctrl+P). Document de démonstration : ce n'est pas une facture fiscale."""
    order, items = own_order(oid)
    if order["status"] == "Annulée":
        flash("Une commande annulée n'a pas de facture.", "error")
        return redirect(url_for("orders.order_tracking", oid=oid))
    return render_template("invoice.html", order=order, items=items, delivery_info=DELIVERY, payment_methods=PAYMENT_METHODS,
                           subtotal=sum(i["unit_price"] * i["quantity"] for i in items))
