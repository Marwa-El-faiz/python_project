"""Logique de commande sans Flask : totaux et enregistrement atomique d'une commande (A11)."""
from datetime import datetime, timedelta, timezone

import settings
from config import DELIVERY, EXPRESS_FEE, FREE_SHIPPING, PAYMENT_METHODS, RETURN_DAYS, SHIPPING_FEE

FMT = "%Y-%m-%d %H:%M:%S"


def utc_now():
    return datetime.now(timezone.utc).strftime(FMT)


def shipping_fee(subtotal, delivery="standard", conf=None):
    """`conf` : réglages de la boutique (settings.load) ; à défaut, les valeurs de config.py."""
    conf = conf or {"express_fee": EXPRESS_FEE, "free_shipping": FREE_SHIPPING, "shipping_fee": SHIPPING_FEE}
    if subtotal <= 0:
        return 0
    if delivery == "express":
        return conf["express_fee"]
    return 0 if subtotal >= conf["free_shipping"] else conf["shipping_fee"]


def promo_check(conn, code, subtotal=None, today=None):
    """Contrôle un code promo (actif, non expiré, montant minimum, limite d'utilisations).
    Retourne (pourcentage, None) si valable, sinon (0, message). Sans `subtotal`, le montant minimum n'est pas contrôlé."""
    if not code:
        return 0, None
    row = conn.execute("SELECT * FROM promo_codes WHERE code = ?", (code,)).fetchone()
    if not row or not row["active"]:
        return 0, "Ce code promo n'est pas valide."
    today = today or utc_now()[:10]
    if row["expires_at"] and today > row["expires_at"][:10]:
        return 0, "Ce code promo a expiré."
    if row["max_uses"] is not None:
        used = conn.execute("SELECT COUNT(*) FROM orders WHERE promo_code = ? AND status != 'Annulée'", (code,)).fetchone()[0]
        if used >= row["max_uses"]:
            return 0, "Ce code promo a atteint son nombre maximal d'utilisations."
    if subtotal is not None and subtotal < (row["min_amount"] or 0):
        return 0, "Ce code est valable à partir de %d MAD d'achats." % row["min_amount"]
    return row["percent"], None


def promo_percent(conn, code, subtotal=None):
    return promo_check(conn, code, subtotal)[0]


def compute_totals(subtotal, percent=0, delivery="standard", conf=None):
    discount = round(subtotal * percent / 100)
    shipping = shipping_fee(subtotal, delivery, conf)
    return dict(subtotal=subtotal, discount=discount, shipping=shipping, total=subtotal - discount + shipping)


def log_status(conn, order_id, status, by="client", note=None):
    """Historique des statuts d'une commande (la validation est faite par l'appelant)."""
    conn.execute("INSERT INTO order_history (order_id, status, by_who, note, created_at) VALUES (?,?,?,?,?)",
                 (order_id, status, by, note, utc_now()))


def log_stock(conn, product_id, delta, reason, by="système"):
    if delta:
        conn.execute("INSERT INTO stock_movements (product_id, delta, reason, by_who, created_at) VALUES (?,?,?,?,?)",
                     (product_id, delta, reason, by, utc_now()))


def place_order(conn, user_id, info, delivery="standard", promo_code=None, payment_method="card"):
    """Enregistre la commande dans UNE transaction. Retourne (order_id, None) ou (None, problèmes).

    Pour chaque article : UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?
    Si une seule ligne n'est pas mise à jour (rowcount = 0), tout est annulé : aucun stock n'est débité.
    `problèmes` est « vide » (panier vide) ou une liste de {id, name, wanted, available}.
    `conn` : connexion sqlite3 (row_factory = sqlite3.Row), sans transaction en cours.
    """
    if delivery not in DELIVERY:
        delivery = "standard"
    if payment_method not in PAYMENT_METHODS:
        payment_method = "card"
    conn.execute("BEGIN IMMEDIATE")                  # verrou d'écriture : deux commandes simultanées passent l'une après l'autre
    try:
        rows = conn.execute("""SELECT c.product_id, c.quantity, p.name, p.price FROM cart_items c
                               JOIN products p ON p.id = c.product_id WHERE c.user_id = ? ORDER BY c.id""",
                            (user_id,)).fetchall()
        if not rows:
            conn.rollback()
            return None, "vide"
        failed = []
        for r in rows:
            cur = conn.execute("UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                               (r["quantity"], r["product_id"], r["quantity"]))
            if cur.rowcount != 1:
                failed.append(r)
        if failed:
            conn.rollback()                          # annule aussi les articles déjà débités dans cette commande
            problems = []
            for r in failed:
                stock = conn.execute("SELECT stock FROM products WHERE id = ?", (r["product_id"],)).fetchone()[0]
                problems.append(dict(id=r["product_id"], name=r["name"], wanted=r["quantity"], available=max(0, stock)))
            return None, problems
        subtotal = sum(r["price"] * r["quantity"] for r in rows)
        percent = promo_percent(conn, promo_code, subtotal)
        code = promo_code if percent else None
        t = compute_totals(subtotal, percent, delivery, settings.load(conn))
        cur = conn.execute("""INSERT INTO orders (user_id, total, shipping, discount, delivery, promo_code, full_name, address, city, phone,
                              payment_method, terms_accepted_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (user_id, t["total"], t["shipping"], t["discount"], delivery, code,
                            info["full_name"], info["address"], info["city"], info["phone"], payment_method, utc_now()))
        order_id = cur.lastrowid
        log_status(conn, order_id, "Confirmée", "client")
        for r in rows:
            log_stock(conn, r["product_id"], -r["quantity"], "Vente VIS-%05d" % order_id, "client")
        conn.executemany("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?,?,?,?)",
                         [(order_id, r["product_id"], r["quantity"], r["price"]) for r in rows])
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
        conn.commit()
        return order_id, None
    except Exception:
        conn.rollback()
        raise


def fix_cart(conn, user_id, problems):
    """Après un échec : ramène chaque ligne du panier au stock disponible (retire l'article s'il n'en reste plus)."""
    for p in problems:
        if p["available"] > 0:
            conn.execute("UPDATE cart_items SET quantity = ? WHERE user_id = ? AND product_id = ?",
                         (p["available"], user_id, p["id"]))
        else:
            conn.execute("DELETE FROM cart_items WHERE user_id = ? AND product_id = ?", (user_id, p["id"]))
    conn.commit()


# ----------------------------------------------------------------------------- annulation, retours, retour en stock
def restock(conn, order_id, reason="Annulation / retour", by="système"):
    """Remet en stock les articles d'une commande ; prévient les clients qui attendaient un produit épuisé (alertes)."""
    for r in conn.execute("SELECT product_id, quantity FROM order_items WHERE order_id = ?", (order_id,)).fetchall():
        before = conn.execute("SELECT stock FROM products WHERE id = ?", (r["product_id"],)).fetchone()[0]
        conn.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (r["quantity"], r["product_id"]))
        log_stock(conn, r["product_id"], r["quantity"], "%s VIS-%05d" % (reason, order_id), by)
        if before <= 0:
            notify_back_in_stock(conn, r["product_id"])


def notify_back_in_stock(conn, product_id):
    """Marque les alertes « retour en stock » de ce produit comme déclenchées (l'espace compte les affiche)."""
    conn.execute("UPDATE stock_alerts SET notified_at = ? WHERE product_id = ? AND notified_at IS NULL", (utc_now(), product_id))


def cancel_order(conn, order_id, user_id):
    """Annule une commande « Confirmée » du client et remet le stock, dans UNE transaction. Retourne (ok, message)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        order = conn.execute("SELECT status FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)).fetchone()
        if not order:
            conn.rollback()
            return False, "Commande introuvable."
        if order["status"] != "Confirmée":
            conn.rollback()
            return False, "Cette commande ne peut plus être annulée (statut « %s »)." % order["status"]
        restock(conn, order_id, "Annulation client", "client")
        conn.execute("UPDATE orders SET status = 'Annulée', cancelled_at = ? WHERE id = ?", (utc_now(), order_id))
        log_status(conn, order_id, "Annulée", "client")
        conn.commit()
        return True, "Commande annulée, le stock a été remis à disposition."
    except Exception:
        conn.rollback()
        raise


def return_deadline(order, days=None):
    """Date limite de demande de retour (livraison + délai de retour), ou None si la commande n'est pas livrée."""
    if not order["delivered_at"]:
        return None
    return datetime.strptime(order["delivered_at"], FMT) + timedelta(days=RETURN_DAYS if days is None else days)


def can_request_return(order, now=None, days=None):
    """(autorisé, raison du refus). `days` : délai de retour des réglages (à défaut RETURN_DAYS)."""
    days = RETURN_DAYS if days is None else days
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    if order["status"] != "Livrée":
        return False, "Un retour n'est possible que pour une commande livrée."
    if order["return_refused_at"]:
        return False, "Votre demande de retour a déjà été examinée et refusée."
    deadline = return_deadline(order, days)
    if deadline is None or now > deadline:
        return False, "Le délai de retour de %d jours est dépassé." % days
    return True, ""


def request_return(conn, order_id, user_id, reason, now=None):
    order = conn.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)).fetchone()
    if not order:
        return False, "Commande introuvable."
    ok, why = can_request_return(order, now, settings.load(conn)["return_days"])
    if not ok:
        return False, why
    cur = conn.execute("""UPDATE orders SET status = 'Retour demandé', return_requested_at = ?, return_reason = ?
                          WHERE id = ? AND status = 'Livrée'""", (utc_now(), (reason or "").strip()[:300] or None, order_id))
    if cur.rowcount == 1:
        log_status(conn, order_id, "Retour demandé", "client", (reason or "").strip()[:300] or None)
    conn.commit()
    return cur.rowcount == 1, "Votre demande de retour est enregistrée."


def decide_return(conn, order_id, accept, by="admin"):
    """Administration : accepte (stock remis, « Retournée ») ou refuse (retour à « Livrée »). Retourne True si la demande existait."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        order = conn.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order or order["status"] != "Retour demandé":
            conn.rollback()
            return False
        if accept:
            restock(conn, order_id, "Retour accepté", by)
            conn.execute("UPDATE orders SET status = 'Retournée' WHERE id = ?", (order_id,))
            log_status(conn, order_id, "Retournée", by)
        else:
            conn.execute("UPDATE orders SET status = 'Livrée', return_refused_at = ? WHERE id = ?", (utc_now(), order_id))
            log_status(conn, order_id, "Livrée", by, "Retour refusé")
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def admin_cancel(conn, order_id, reason, by):
    """Annulation par l'administration (statuts Confirmée, Préparée, Expédiée) : stock remis, motif et historique. Retourne (ok, message)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        order = conn.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order or order["status"] not in ("Confirmée", "Préparée", "Expédiée"):
            conn.rollback()
            return False, "Cette commande ne peut plus être annulée."
        restock(conn, order_id, "Annulation admin", by)
        conn.execute("UPDATE orders SET status = 'Annulée', cancelled_at = ?, cancel_reason = ? WHERE id = ?",
                     (utc_now(), (reason or "").strip()[:300] or None, order_id))
        log_status(conn, order_id, "Annulée", by, (reason or "").strip()[:300] or None)
        conn.commit()
        return True, "Commande annulée, stock remis à disposition."
    except Exception:
        conn.rollback()
        raise
