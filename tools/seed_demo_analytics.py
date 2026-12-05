"""Données de démonstration réalistes pour les tableaux de bord de l'administration (graphiques, courbes, rapports).

Usage (depuis la racine du projet) :
    python tools/seed_demo_analytics.py                  # génère les données si elles n'existent pas déjà
    python tools/seed_demo_analytics.py --reset-demo     # supprime les données de démo puis les régénère
    python tools/seed_demo_analytics.py --remove-demo    # supprime seulement les données de démo
    python tools/seed_demo_analytics.py --seed 7 --orders 2200 --searches 3000 [chemin/autre.db]

Principes :
  * les dates sont calculées par rapport à AUJOURD'HUI (aucune date figée) ;
  * la graine aléatoire est fixe (--seed 42 par défaut) : mêmes données à chaque exécution du même jour ;
  * seules les lignes « démo » sont créées ET supprimées, les vraies données ne sont jamais touchées.

Comment les lignes de démo sont repérées :
  utilisateurs  e-mail en @demo.vistora.ma            commandes   admin_note = '[demo]'
  recherches    q = '[demo]'                          votes       voter commençant par 'ademo'
  stock         by_who = '[demo]'                     journal     admin_email = demo.admin@ / demo.manager@vistora.ma
  messages      e-mail en @demo.vistora.ma            avis        auteur = un utilisateur de démo
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from config import EXPRESS_FEE, FREE_SHIPPING, SHIPPING_FEE          # noqa: E402  (mêmes règles de livraison que la boutique)
from database.migrate import DB_PATH, migrate                         # noqa: E402

FMT = "%Y-%m-%d %H:%M:%S"
DEMO_DOMAIN = "@demo.vistora.ma"
DEMO_NOTE = "[demo]"
DEMO_ADMINS = ("demo.admin@vistora.ma", "demo.manager@vistora.ma")
ENGINE = "baseline (couleur + contours + silhouette)"                 # même libellé que blueprints/search.py::engine_name()

FIRST = ["Yasmine", "Salma", "Amine", "Sara", "Youssef", "Imane", "Omar", "Khadija", "Mehdi", "Hajar", "Anas", "Nadia", "Reda",
         "Meryem", "Ayoub", "Zineb", "Hamza", "Soukaina", "Walid", "Ghita", "Karim", "Lamia", "Bilal", "Houda", "Tarik", "Asmae"]
LAST = ["El Mansouri", "Benani", "Alaoui", "Idrissi", "Tazi", "Berrada", "Fassi", "Chraibi", "Lahlou", "Bennani", "Zniber",
        "Kettani", "Skalli", "Amrani", "Naciri", "Ouazzani", "Haddad", "Rifi", "Sebti", "Mernissi"]
CITIES = [("Casablanca", 24), ("Rabat", 12), ("Marrakech", 11), ("Tanger", 9), ("Fès", 9), ("Agadir", 7), ("Meknès", 5),
          ("Oujda", 4), ("Kénitra", 4), ("Tétouan", 4), ("Salé", 4), ("Témara", 3), ("El Jadida", 2), ("Nador", 2)]
STREETS = ["Mohammed V", "Hassan II", "Al Massira", "des FAR", "Ibn Sina", "Allal Ben Abdellah", "Moulay Youssef", "Al Qods"]
SEASON = {1: 1.15, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0, 6: 1.05, 7: 1.2, 8: 1.1, 9: 1.0, 10: 1.05, 11: 1.35, 12: 1.5}   # soldes et fêtes
DOW = [0.85, 0.85, 0.9, 0.95, 1.2, 1.3, 1.25]                          # lundi → dimanche : pic vendredi-dimanche
HOUR_W = np.array([.15, .1, .08, .06, .06, .1, .2, .35, .5, .65, .75, .85, 1.0, 1.0, .95, .75, .6, .55, .6, .7, .95, 1.0, .95, .6])
HOUR_P = HOUR_W / HOUR_W.sum()                                          # pics 12-14 h et 20-23 h
CANCEL_WHY = ["Annulée par le client", "Paiement refusé", "Rupture de stock", "Adresse de livraison incorrecte"]
RETURN_WHY = ["Article différent de la photo", "Changement d'avis", "Taille inadaptée", "Article défectueux"]
REVIEWS = {5: [("Très satisfaite", "Qualité au rendez-vous, livraison rapide."), ("Parfait", "Conforme à la photo, je recommande.")],
           4: [("Très bien", "Bon produit, petit retard de livraison."), ("Satisfait", "Bon rapport qualité-prix.")],
           3: [("Correct", "Convient, sans plus."), ("Moyen", "Matière un peu fine pour le prix.")],
           2: [("Décevant", "La couleur diffère de la photo.")], 1: [("À éviter", "Reçu abîmé, retour demandé.")]}
SUBJECTS = ["Question sur la livraison", "Taille", "Retour", "Suivi de ma commande", "Code promo", "Produit en rupture", "Facture"]
ACTIONS = ["commande VIS-%05d : Confirmée -> Préparée", "commande VIS-%05d : Préparée -> Expédiée", "commande VIS-%05d : Expédiée -> Livrée",
           "produit modifié : #%d", "stock ajusté : produit #%d", "avis masqué #%d", "message traité #%d"]
FIXED_ACTIONS = ["connexion administrateur", "export CSV des ventes", "export CSV des produits", "réindexation du moteur d'image",
                 "réglage modifié : seuil de similarité", "code promo ETE15 désactivé", "code promo ETE15 activé"]


def stamp(dt):
    return dt.strftime(FMT)


def reset_demo(conn):
    """Supprime toutes les lignes de démo (et seulement elles). Retourne le nombre d'utilisateurs de démo retirés."""
    demo_users = "(SELECT id FROM users WHERE email LIKE '%%%s')" % DEMO_DOMAIN
    demo_orders = "(SELECT id FROM orders WHERE admin_note = '%s')" % DEMO_NOTE
    for sql in ("DELETE FROM order_items WHERE order_id IN " + demo_orders,
                "DELETE FROM order_history WHERE order_id IN " + demo_orders,
                "DELETE FROM orders WHERE admin_note = '%s'" % DEMO_NOTE,
                "DELETE FROM reviews WHERE user_id IN " + demo_users,
                "DELETE FROM visual_searches WHERE q = '%s'" % DEMO_NOTE,
                "DELETE FROM search_feedback WHERE voter LIKE 'ademo%'",
                "DELETE FROM stock_movements WHERE by_who = '%s'" % DEMO_NOTE,
                "DELETE FROM audit_log WHERE admin_email IN ('%s','%s')" % DEMO_ADMINS,
                "DELETE FROM contact_messages WHERE email LIKE '%%%s'" % DEMO_DOMAIN):
        conn.execute(sql)
    return conn.execute("DELETE FROM users WHERE email LIKE '%%%s'" % DEMO_DOMAIN).rowcount


def has_demo(conn):
    return conn.execute("SELECT 1 FROM users WHERE email LIKE ? LIMIT 1", ("%" + DEMO_DOMAIN,)).fetchone() is not None


def day_weights(now, days, growth_per_month, total, use_season=True):
    """[(jour, nombre moyen d'événements)] : tendance de croissance × saison × jour de semaine, normalisé pour viser `total`."""
    rows = []
    for i in range(days):
        day = (now - timedelta(days=days - 1 - i)).replace(hour=0, minute=0, second=0, microsecond=0)
        months_ago = (days - 1 - i) / 30.4
        rows.append((day, (1 + growth_per_month) ** (-months_ago) * (SEASON[day.month] if use_season else 1.0) * DOW[day.weekday()]))
    scale = total / sum(w for _, w in rows)
    return [(d, w * scale) for d, w in rows]


def timestamps(rng, now, days, growth, total, use_season=True):
    """Horodatages triés (≤ maintenant) : nombre par jour tiré selon Poisson, heure selon la courbe de la journée."""
    out = []
    for day, lam in day_weights(now, days, growth, total, use_season):
        for hour in rng.choice(24, size=int(rng.poisson(lam)), p=HOUR_P):
            ts = day + timedelta(hours=int(hour), minutes=int(rng.integers(0, 60)), seconds=int(rng.integers(0, 60)))
            if ts <= now:
                out.append(ts)
    return sorted(out)


def pick(rng, pairs):
    return pairs[int(rng.choice(len(pairs), p=np.array([w for _, w in pairs], float) / sum(w for _, w in pairs)))][0]


def make_customer(conn, rng, created, serial):
    name = "%s %s" % (FIRST[int(rng.integers(len(FIRST)))], LAST[int(rng.integers(len(LAST)))])
    email = "%s.%d%s" % (name.lower().replace(" ", ".").replace("é", "e"), serial, DEMO_DOMAIN)
    uid = conn.execute("INSERT INTO users (name, email, password_hash, is_admin, created_at) VALUES (?,?,?,0,?)",
                       (name, email, "!", stamp(created))).lastrowid         # « ! » : hash invalide, ces comptes ne peuvent pas se connecter
    return dict(id=uid, name=name, created=created, orders=0)


def seed_orders(conn, rng, now, n_orders, p_new):
    products = conn.execute("SELECT id, price, category FROM products WHERE active = 1").fetchall()
    ids, prices = [p[0] for p in products], np.array([p[1] for p in products], float)
    pop = rng.lognormal(0, 1.0, len(ids)) / (prices / 300.0) ** 0.3          # popularité : quelques produits phares, longue traîne
    pop /= pop.sum()
    promos = [dict(code=r[0], pct=r[1], exp=r[2], min=r[3], max=r[4], used=0) for r in conn.execute(
        "SELECT code, percent, expires_at, min_amount, max_uses FROM promo_codes WHERE active = 1")]
    customers, orders, items_by_order, serial = [], [], {}, 0
    existing_reviews = {(r[0], r[1]) for r in conn.execute("SELECT user_id, product_id FROM reviews")}
    for ts in timestamps(rng, now, 365, 0.04, n_orders):
        new = not customers or rng.random() < p_new
        if new:
            serial += 1
            cust = make_customer(conn, rng, ts - timedelta(minutes=int(rng.integers(2, 90))), serial)
            customers.append(cust)
        else:
            cust = customers[int(rng.integers(len(customers)))]
        n_items = min(len(ids), int(rng.choice([1, 2, 3, 4], p=[.52, .30, .12, .06])))
        chosen = rng.choice(len(ids), size=n_items, replace=False, p=pop) if n_items < len(ids) else range(len(ids))
        lines = [(ids[int(i)], int(rng.choice([1, 2, 3], p=[.85, .12, .03])), float(prices[int(i)])) for i in chosen]
        subtotal = sum(q * p for _, q, p in lines)
        delivery = "express" if rng.random() < 0.22 else "standard"
        shipping = EXPRESS_FEE if delivery == "express" else (0 if subtotal >= FREE_SHIPPING else SHIPPING_FEE)
        code, discount = None, 0
        if rng.random() < (0.35 if new else 0.2):                            # codes promo réels de la base, avec leurs conditions
            ok = [p for p in promos if subtotal >= p["min"] and (not p["exp"] or p["exp"] >= ts.strftime("%Y-%m-%d"))
                  and (p["max"] is None or p["used"] < p["max"])]
            if ok:
                chosen_promo = ok[int(rng.integers(len(ok)))]
                chosen_promo["used"] += 1
                code, discount = chosen_promo["code"], round(subtotal * chosen_promo["pct"] / 100)
        history = [("Confirmée", ts, "client", None)]
        status, delivered_at, cancelled_at, ret_at, ret_why, cancel_why = "Confirmée", None, None, None, None, None
        prep = ts + timedelta(hours=float(rng.uniform(2, 20)))
        ship = prep + timedelta(hours=float(rng.uniform(8, 30)))
        done = ship + timedelta(hours=float(rng.uniform(12, 36) if delivery == "express" else rng.uniform(48, 96)))
        roll = rng.random()
        if roll < 0.08:                                                       # ≈ 8 % d'annulations
            cancelled_at = min(ts + timedelta(hours=float(rng.uniform(0.5, 36))), now)
            status, cancel_why = "Annulée", CANCEL_WHY[int(rng.integers(len(CANCEL_WHY)))]
            history.append(("Annulée", cancelled_at, "client" if rng.random() < .6 else "admin", cancel_why))
        else:
            for label, when in (("Préparée", prep), ("Expédiée", ship), ("Livrée", done)):
                if when <= now:
                    status = label
                    history.append((label, when, "admin", None))
            if status == "Livrée":
                delivered_at = done
                req = done + timedelta(days=float(rng.uniform(1, 7)))
                if roll < 0.12 and req <= now:                                # ≈ 4 % de retours (dont ¼ encore en cours)
                    ret_at, ret_why = req, RETURN_WHY[int(rng.integers(len(RETURN_WHY)))]
                    status = "Retour demandé" if rng.random() < .25 else "Retournée"
                    history.append(("Retour demandé", req, "client", ret_why))
                    if status == "Retournée":
                        history.append(("Retournée", min(req + timedelta(days=float(rng.uniform(2, 6))), now), "admin", None))
        cust["orders"] += 1
        address = "%d rue %s" % (int(rng.integers(1, 120)), STREETS[int(rng.integers(len(STREETS)))])
        city = pick(rng, CITIES)
        oid = conn.execute(
            """INSERT INTO orders (user_id, total, shipping, discount, status, delivery, promo_code, full_name, address, city, phone,
                                   created_at, payment_method, terms_accepted_at, delivered_at, cancelled_at, return_requested_at,
                                   return_reason, admin_note, cancel_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cust["id"], subtotal - discount + shipping, shipping, discount, status, delivery, code, cust["name"], address, city,
             "06%08d" % int(rng.integers(0, 10 ** 8)), stamp(ts), "cod" if rng.random() < .42 else "card", stamp(ts),
             stamp(delivered_at) if delivered_at else None, stamp(cancelled_at) if cancelled_at else None,
             stamp(ret_at) if ret_at else None, ret_why, DEMO_NOTE, cancel_why)).lastrowid
        conn.executemany("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?,?,?,?)",
                         [(oid, pid, q, p) for pid, q, p in lines])
        conn.executemany("INSERT INTO order_history (order_id, status, by_who, note, created_at) VALUES (?,?,?,?,?)",
                         [(oid, s, who, note, stamp(when)) for s, when, who, note in history])
        orders.append(dict(id=oid, ts=ts, status=status, user=cust["id"], delivered=delivered_at))
        items_by_order[oid] = lines
    extra = int(len(customers) * 0.12)                                        # comptes créés mais sans commande
    for _ in range(extra):
        serial += 1
        created = now - timedelta(days=float(rng.beta(1.6, 1.0) * 365), hours=float(rng.uniform(0, 24)))
        customers.append(make_customer(conn, rng, min(created, now - timedelta(hours=1)), serial))
    return customers, orders, items_by_order, existing_reviews


def seed_stock(conn, rng, now, orders, items_by_order):
    rows = []
    for o in orders:
        if o["status"] != "Annulée":
            rows += [(pid, -q, "Vente VIS-%05d" % o["id"], DEMO_NOTE, stamp(o["ts"])) for pid, q, _ in items_by_order[o["id"]]]
    sold = sorted({pid for o in orders for pid, _, _ in items_by_order[o["id"]]})
    for _ in range(min(250, 2 * len(sold))):
        when = now - timedelta(days=float(rng.uniform(0, 365)))
        rows.append((sold[int(rng.integers(len(sold)))], int(rng.integers(20, 121)), "Réassort fournisseur", DEMO_NOTE, stamp(when)))
    for _ in range(min(60, len(sold))):
        when = now - timedelta(days=float(rng.uniform(0, 365)))
        rows.append((sold[int(rng.integers(len(sold)))], int(rng.choice([-5, -3, -2, -1, 1, 2, 3])), "Ajustement d'inventaire", DEMO_NOTE, stamp(when)))
    conn.executemany("INSERT INTO stock_movements (product_id, delta, reason, by_who, created_at) VALUES (?,?,?,?,?)", rows)
    return len(rows)


def seed_reviews(conn, rng, now, orders, items_by_order, existing):
    n = 0
    for o in orders:
        if o["status"] == "Livrée" and rng.random() < 0.18:
            pid = items_by_order[o["id"]][int(rng.integers(len(items_by_order[o["id"]])))][0]
            if (o["user"], pid) in existing:
                continue
            existing.add((o["user"], pid))
            rating = int(rng.choice([5, 4, 3, 2, 1], p=[.48, .30, .12, .06, .04]))
            title, comment = REVIEWS[rating][int(rng.integers(len(REVIEWS[rating])))]
            when = min(o["delivered"] + timedelta(days=float(rng.uniform(1, 10))), now)
            conn.execute("INSERT INTO reviews (user_id, product_id, rating, title, comment, created_at) VALUES (?,?,?,?,?,?)",
                         (o["user"], pid, rating, title, comment, stamp(when)))
            n += 1
    return n


def seed_searches(conn, rng, now, n_searches, customers):
    """Recherches par image sur 90 jours + votes (avec rang et score). Les produits « mal notés » sont tirés au hasard et fixes."""
    by_cat = {}
    for pid, cat in conn.execute("SELECT id, category FROM products WHERE active = 1"):
        by_cat.setdefault(cat, []).append(pid)
    cats = sorted(by_cat)
    cat_w = np.array([{"Mode": .82, "Artisanat": .06, "Maison": .05, "Beauté": .03, "Électronique": .02, "Jouets": .02}.get(c, .02) for c in cats])
    cat_p = cat_w / cat_w.sum()
    bad = set(int(x) for x in rng.choice(by_cat.get("Mode", by_cat[cats[0]]), size=min(8, len(by_cat.get("Mode", by_cat[cats[0]]))), replace=False))
    users = sorted(customers, key=lambda c: c["created"])
    created = [c["created"] for c in users]
    searches = votes = 0
    for idx, ts in enumerate(timestamps(rng, now, 90, 0.5, n_searches, use_season=False)):
        known = bisect_right(created, ts)                                      # seuls les comptes déjà inscrits ont pu chercher
        user = users[int(rng.integers(known))]["id"] if known and rng.random() < 0.30 else None
        duration = int(np.clip(rng.lognormal(np.log(320), 0.45), 120, 900))
        source = str(rng.choice(["upload", "camera", "crop"], p=[.72, .20, .08]))
        if rng.random() < 0.06:                                                # ≈ 6 % sans résultat
            conn.execute("""INSERT INTO visual_searches (user_id, q, ranked, created_at, duration_ms, top_score, result_count, top_category,
                            engine, threshold_mode, source) VALUES (?,?,?,?,?,?,0,NULL,?,?,?)""",
                         (user, DEMO_NOTE, "[]", stamp(ts), duration, round(float(rng.uniform(.10, .38)), 4), ENGINE, "absolute", source))
            searches += 1
            continue
        cat = cats[int(rng.choice(len(cats), p=cat_p))]
        pool = by_cat[cat]
        n = int(np.clip(rng.gamma(2.2, 3.5), 1, min(24, len(pool))))
        top = float(np.clip(rng.beta(7, 2.8), .42, .99))
        products = [int(x) for x in rng.choice(pool, size=n, replace=False)]
        if cat == "Mode" and n > 1 and rng.random() < 0.12:                    # un produit « à problème » revient souvent
            b = int(rng.choice(sorted(bad)))
            if b not in products:
                products[int(rng.integers(1, n))] = b
        scores = [round(top - (top - .42) * (k / max(n - 1, 1)) ** 0.9, 4) for k in range(n)]
        ranked = list(zip(products, scores))
        conn.execute("""INSERT INTO visual_searches (user_id, q, ranked, created_at, duration_ms, top_score, result_count, top_category,
                        engine, threshold_mode, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (user, DEMO_NOTE, json.dumps([[p, s] for p, s in ranked]), stamp(ts), duration, round(top, 4), n, cat, ENGINE,
                      "absolute", source))
        searches += 1
        if rng.random() < 0.13:                                                # ≈ 13 % des recherches reçoivent des votes
            qh = "demo" + hashlib.sha1(str(idx).encode()).hexdigest()[:12]
            voter = "ademo%06x" % int(rng.integers(0, 16 ** 6))
            k_votes = min(n, 1 + int(rng.random() < .35) + int(rng.random() < .10))
            w = 1.0 / (np.arange(min(n, 8)) + 1)
            for pos in rng.choice(len(w), size=min(k_votes, len(w)), replace=False, p=w / w.sum()):
                pos = int(pos)
                p_pos = 0.15 if ranked[pos][0] in bad else max(.50, .83 - .035 * pos)   # ≈ 70-80 % de votes positifs au global
                conn.execute("""INSERT OR IGNORE INTO search_feedback (voter, product_id, vote, query_hash, rank, score, created_at)
                                VALUES (?,?,?,?,?,?,?)""", (voter, ranked[pos][0], 1 if rng.random() < p_pos else -1, qh, pos + 1,
                                                            ranked[pos][1], stamp(ts + timedelta(seconds=int(rng.integers(5, 120))))))
                votes += 1
    return searches, votes


def seed_journal_and_messages(conn, rng, now, orders, products_sold):
    rows = []
    for _ in range(200):
        when = now - timedelta(days=float(rng.uniform(0, 90)), minutes=float(rng.uniform(0, 600)))
        if rng.random() < 0.35:
            action = FIXED_ACTIONS[int(rng.integers(len(FIXED_ACTIONS)))]
        else:
            template = ACTIONS[int(rng.integers(len(ACTIONS)))]
            action = template % (orders[int(rng.integers(len(orders)))]["id"] if "commande" in template else
                                 (products_sold[int(rng.integers(len(products_sold)))] if products_sold else 1))
        rows.append((DEMO_ADMINS[0] if rng.random() < .65 else DEMO_ADMINS[1], action, stamp(when)))
    conn.executemany("INSERT INTO audit_log (admin_email, action, created_at) VALUES (?,?,?)", rows)
    n_msg = 0
    for i in range(25):
        when = now - timedelta(days=float(rng.uniform(0, 60)))
        name = "%s %s" % (FIRST[int(rng.integers(len(FIRST)))], LAST[int(rng.integers(len(LAST)))])
        handled = rng.random() < 0.7
        replied = handled and rng.random() < 0.6
        conn.execute("""INSERT INTO contact_messages (name, email, subject, message, handled, created_at, reply, replied_at)
                        VALUES (?,?,?,?,?,?,?,?)""",
                     (name, "contact%d%s" % (i, DEMO_DOMAIN), SUBJECTS[int(rng.integers(len(SUBJECTS)))],
                      "Bonjour, j'aurais besoin d'une précision à ce sujet. Merci d'avance.", int(handled), stamp(when),
                      "Bonjour, merci pour votre message : nous revenons vers vous rapidement." if replied else None,
                      stamp(when + timedelta(hours=float(rng.uniform(1, 30)))) if replied else None))
        n_msg += 1
    return len(rows), n_msg


def main(argv=None):
    ap = argparse.ArgumentParser(description="Données de démonstration pour l'administration Vistora.")
    ap.add_argument("db", nargs="?", default=DB_PATH, help="base SQLite (par défaut database/products.db)")
    ap.add_argument("--reset-demo", action="store_true", help="supprime les données de démo puis les régénère")
    ap.add_argument("--remove-demo", action="store_true", help="supprime les données de démo et s'arrête")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--orders", type=int, default=1800, help="nombre de commandes sur 12 mois")
    ap.add_argument("--searches", type=int, default=3000, help="nombre de recherches par image sur 90 jours")
    ap.add_argument("--new-customer-rate", type=float, default=0.72, help="part des commandes passées par un nouveau client")
    args = ap.parse_args(argv)

    migrate(args.db)                                                           # garantit les colonnes v4 (idempotent)
    conn = sqlite3.connect(args.db)
    try:
        if args.remove_demo or args.reset_demo:
            print("Données de démo supprimées (%d comptes de démonstration)." % reset_demo(conn))
            conn.commit()
            if args.remove_demo:
                return 0
        elif has_demo(conn):
            print("Les données de démo existent déjà : rien à faire (utilisez --reset-demo pour les régénérer).")
            return 0
        if conn.execute("SELECT COUNT(*) FROM products WHERE active = 1").fetchone()[0] == 0:
            raise SystemExit("Aucun produit actif : importez d'abord le catalogue.")
        rng, now = np.random.default_rng(args.seed), datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        customers, orders, items_by_order, existing = seed_orders(conn, rng, now, args.orders, args.new_customer_rate)
        movements = seed_stock(conn, rng, now, orders, items_by_order)
        reviews = seed_reviews(conn, rng, now, orders, items_by_order, existing)
        searches, votes = seed_searches(conn, rng, now, args.searches, customers)
        sold = sorted({pid for o in orders for pid, _, _ in items_by_order[o["id"]]})
        journal, messages = seed_journal_and_messages(conn, rng, now, orders, sold)
        conn.commit()
    except BaseException:
        conn.rollback()                                                        # tout ou rien : jamais de données à moitié générées
        raise
    finally:
        conn.close()
    repeat = sum(1 for c in customers if c["orders"] >= 2)
    buyers = sum(1 for c in customers if c["orders"] >= 1)
    print("Données de démo générées (graine %d, ancrées sur le %s) :" % (args.seed, now.strftime("%d/%m/%Y")))
    print("  %5d clients (dont %.0f %% des acheteurs avec 2 commandes ou plus)" % (len(customers), 100 * repeat / max(buyers, 1)))
    print("  %5d commandes sur 12 mois" % len(orders))
    print("  %5d recherches par image, %d votes" % (searches, votes))
    print("  %5d mouvements de stock, %d avis, %d actions de journal, %d messages" % (movements, reviews, journal, messages))
    print("Pour les supprimer : python tools/seed_demo_analytics.py --remove-demo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
