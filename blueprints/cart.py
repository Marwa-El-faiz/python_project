"""Panier et code promo."""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for

from blueprints.auth import current_user, login_required
import settings
from checkout import compute_totals, promo_check
from db import get_db

bp = Blueprint("cart", __name__)


def cart_summary(delivery="standard"):
    db, uid = get_db(), current_user()["id"]
    rows = db.execute("""SELECT c.id AS item_id, c.quantity, p.* FROM cart_items c
                         JOIN products p ON p.id = c.product_id WHERE c.user_id = ? ORDER BY c.id""", (uid,)).fetchall()
    subtotal = sum(r["price"] * r["quantity"] for r in rows)
    conf = settings.load(db)
    free = conf["free_shipping"]
    code = session.get("promo")
    percent = promo_check(db, code, subtotal)[0] if code else 0
    t = compute_totals(subtotal, percent, delivery, conf)  # mêmes calculs que pour la commande (checkout.py)
    return dict(rows=rows, code=code if percent else None, delivery=delivery, **t,
                remaining=max(0, free - subtotal), free_shipping=free, progress=min(100, round(subtotal / free * 100)) if free else 100)


@bp.route("/cart")
@login_required
def cart():
    return render_template("cart.html", c=cart_summary())


@bp.route("/cart/add/<int:pid>", methods=["POST"])
@login_required
def cart_add(pid):
    db, uid = get_db(), current_user()["id"]
    p = db.execute("SELECT * FROM products WHERE id = ? AND active = 1", (pid,)).fetchone()
    if not p:
        abort(404)
    qty = max(1, min(request.form.get("quantity", 1, type=int) or 1, 20))
    ajax = request.headers.get("X-Requested-With") == "fetch"
    if p["stock"] <= 0:
        if ajax:
            return jsonify(error="Ce produit est en rupture de stock."), 409
        flash("Ce produit est en rupture de stock.", "error")
        return redirect(request.referrer or url_for("catalog.home"))
    row = db.execute("SELECT quantity FROM cart_items WHERE user_id=? AND product_id=?", (uid, pid)).fetchone()
    new_qty = min((row["quantity"] if row else 0) + qty, p["stock"])
    if row:
        db.execute("UPDATE cart_items SET quantity=? WHERE user_id=? AND product_id=?", (new_qty, uid, pid))
    else:
        db.execute("INSERT INTO cart_items (user_id, product_id, quantity) VALUES (?,?,?)", (uid, pid, new_qty))
    db.commit()
    count = db.execute("SELECT COALESCE(SUM(quantity),0) FROM cart_items WHERE user_id=?", (uid,)).fetchone()[0]
    if ajax:
        return jsonify(count=count)
    return redirect(url_for("cart.cart"))


@bp.route("/cart/update/<int:item_id>", methods=["POST"])
@login_required
def cart_update(item_id):
    db, uid = get_db(), current_user()["id"]
    row = db.execute("""SELECT c.quantity, p.stock FROM cart_items c JOIN products p ON p.id = c.product_id
                        WHERE c.id=? AND c.user_id=?""", (item_id, uid)).fetchone()
    if not row:
        abort(404)
    qty = max(1, min(row["quantity"] + request.form.get("delta", 0, type=int), row["stock"]))
    db.execute("UPDATE cart_items SET quantity=? WHERE id=? AND user_id=?", (qty, item_id, uid))
    db.commit()
    return redirect(url_for("cart.cart"))


@bp.route("/cart/remove/<int:item_id>", methods=["POST"])
@login_required
def cart_remove(item_id):
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE id=? AND user_id=?", (item_id, current_user()["id"]))
    db.commit()
    return redirect(url_for("cart.cart"))


@bp.route("/cart/promo", methods=["POST"])
@login_required
def cart_promo():
    code = request.form.get("code", "").strip().upper()
    db = get_db()
    subtotal = db.execute("SELECT COALESCE(SUM(p.price * c.quantity), 0) FROM cart_items c JOIN products p ON p.id = c.product_id "
                          "WHERE c.user_id = ?", (current_user()["id"],)).fetchone()[0]
    percent, why = promo_check(db, code, subtotal)
    if percent:
        session["promo"] = code
        flash("Code promo appliqué.", "ok")
    else:
        session.pop("promo", None)
        flash(why or "Ce code promo n'est pas valide.", "error")
    return redirect(url_for("cart.cart"))
