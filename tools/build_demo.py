"""Construit la base de DÉMONSTRATION complète (déterministe) : de quoi tester TOUTES les fonctions du site.

    python tools/build_demo.py                # repart de zéro : schéma, comptes, catalogue réel, commandes, avis, index CBIR
    python tools/build_demo.py --no-clothing  # sans le dataset de vêtements (catalogue factice de base seulement)

Étapes : init_db --reset -> seed_db (comptes, 18 produits factices, codes promo) -> import_dataset (photos réelles de vêtements,
catégorie Mode ; remplace les produits Mode factices) -> données de démo (clients, commandes passées par le vrai code de commande
donc stock cohérent, commandes annulées / livrées / retours, avis dont « achat vérifié », avis utiles, favoris, alertes de stock,
votes de pertinence, messages de contact, adresses) -> vecteurs du moteur de référence.
Comptes : admin@vistora.ma / admin123 (super-admin) ; gestionnaire@vistora.ma / gestion123 (gestionnaire) ; yasmine@email.ma, salma@email.ma et client01..client12@email.ma / vistora123.
"""
import argparse
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from werkzeug.security import generate_password_hash      # noqa: E402

from checkout import FMT, place_order                      # noqa: E402
from config import DB_PATH, MA_CITIES                      # noqa: E402

FIRST = ["Amine", "Sara", "Youssef", "Imane", "Hamza", "Nadia", "Omar", "Kenza", "Mehdi", "Lina", "Anas", "Hajar"]
LAST = ["Alaoui", "Benani", "Cherkaoui", "Doukkali", "El Idrissi", "Fassi", "Guessous", "Haddad", "Iraqi", "Jabri", "Kettani", "Lahlou"]
COMMENTS = [(5, "Superbe", "Très bonne qualité, conforme à la photo."), (5, "Parfait", "Livraison rapide, je recommande."),
            (4, "Très bien", "Joli produit, taille correcte."), (4, "Bon rapport qualité-prix", "Rien à redire pour ce prix."),
            (3, "Correct", "Correspond à la description sans plus."), (2, "Décevant", "La couleur est un peu différente."),
            (1, "Pas satisfait", "Ne correspond pas à mes attentes.")]


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def stamp(days_ago, rng=None):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime(FMT)


def add_demo(db_path, seed=2026, log=print):
    rng = random.Random(seed)
    conn = connect(db_path)
    pw = generate_password_hash("vistora123")
    for i in range(1, 13):
        conn.execute("INSERT OR IGNORE INTO users (name, email, password_hash) VALUES (?,?,?)",
                     ("%s %s" % (FIRST[i - 1], LAST[i - 1]), "client%02d@email.ma" % i, pw))
    conn.execute("INSERT OR IGNORE INTO users (name, email, password_hash, is_admin, admin_role) VALUES (?,?,?,1,'manager')",
                 ("Gestionnaire", "gestionnaire@vistora.ma", generate_password_hash("gestion123")))
    for code, pct, exp, mini, mx in (("ETE20", 20, "2027-09-30", 300, 100), ("VIP15", 15, None, 800, 20), ("HIVER10", 10, "2025-01-31", 0, None)):
        conn.execute("INSERT OR IGNORE INTO promo_codes (code, percent, expires_at, min_amount, max_uses) VALUES (?,?,?,?,?)", (code, pct, exp, mini, mx))
    conn.commit()
    users = [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_admin = 0 ORDER BY id")]
    in_stock = [r["id"] for r in conn.execute("SELECT id FROM products WHERE stock > 8 ORDER BY id")]
    promos = ["BIENVENUE10", None, None, None]
    # --- adresses (carnet)
    for uid in users[:8]:
        city = rng.choice(MA_CITIES)
        conn.execute("INSERT INTO addresses (user_id, label, full_name, address, city, phone, is_default) VALUES (?,?,?,?,?,?,1)",
                     (uid, "Domicile", conn.execute("SELECT name FROM users WHERE id = ?", (uid,)).fetchone()[0],
                      "%d rue %s" % (rng.randint(1, 90), rng.choice(["des Orangers", "Hassan II", "Mohammed V", "de la Liberté"])),
                      city, "06%08d" % rng.randint(0, 99999999)))
    # --- commandes passées par le vrai code (stock décrémenté dans la transaction)
    plan = ["Livrée"] * 22 + ["Expédiée"] * 6 + ["Préparée"] * 5 + ["Confirmée"] * 8 + ["Annulée"] * 5 + ["Retour demandé"] * 3 + ["Retournée"] * 3 + ["Livrée_recent"] * 3
    made = []
    for status in plan:
        uid = rng.choice(users)
        city = rng.choice(MA_CITIES)
        for pid in rng.sample(in_stock, rng.randint(1, 3)):
            conn.execute("INSERT OR REPLACE INTO cart_items (user_id, product_id, quantity) VALUES (?,?,?)", (uid, pid, rng.randint(1, 2)))
        conn.commit()
        info = {"full_name": "Client %d" % uid, "address": "%d rue Mohammed V" % rng.randint(1, 80), "city": city, "phone": "0612345678"}
        oid, problems = place_order(conn, uid, info, rng.choice(["standard", "standard", "express"]), rng.choice(promos), rng.choice(["card", "cod"]))
        if not oid:
            continue
        age = rng.randint(10, 60)
        base = {"status": status.replace("_recent", ""), "created": stamp(age)}
        sets = {"created_at": base["created"], "status": base["status"]}
        if status in ("Livrée", "Retour demandé", "Retournée"):
            sets["delivered_at"] = stamp(max(1, age - 4))
        if status == "Livrée_recent":
            sets["delivered_at"] = stamp(rng.randint(1, 3))
        if status == "Annulée":
            sets["cancelled_at"] = stamp(age - 1)
            from checkout import restock
            restock(conn, oid)
        if status in ("Retour demandé", "Retournée"):
            sets.update(return_requested_at=stamp(1), return_reason=rng.choice(["Taille trop petite", "Article différent de la photo", "Changement d'avis"]))
            sets["delivered_at"] = stamp(3)
            if status == "Retournée":
                from checkout import restock
                restock(conn, oid)
        conn.execute("UPDATE orders SET " + ", ".join("%s = ?" % k for k in sets) + " WHERE id = ?", list(sets.values()) + [oid])
        conn.commit()
        made.append((oid, uid, status))
    # --- avis (dont « achat vérifié » : l'auteur a commandé le produit), avis utiles
    bought = conn.execute("""SELECT DISTINCT o.user_id, oi.product_id FROM order_items oi JOIN orders o ON o.id = oi.order_id
                             WHERE o.status NOT IN ('Annulée', 'Retournée')""").fetchall()
    for r in rng.sample(bought, min(len(bought), 45)):
        rating, title, comment = rng.choice(COMMENTS)
        conn.execute("INSERT OR IGNORE INTO reviews (product_id, user_id, rating, title, comment, created_at) VALUES (?,?,?,?,?,?)",
                     (r["product_id"], r["user_id"], rating, title, comment, stamp(rng.randint(0, 40))))
    products = [r["id"] for r in conn.execute("SELECT id FROM products ORDER BY id")]
    for pid in rng.sample(products, 120):                                   # avis d'internautes sans achat (non vérifiés)
        rating, title, comment = rng.choice(COMMENTS)
        conn.execute("INSERT OR IGNORE INTO reviews (product_id, user_id, rating, title, comment, created_at) VALUES (?,?,?,?,?,?)",
                     (pid, rng.choice(users), rating, title, comment, stamp(rng.randint(0, 60))))
    for rid, owner in conn.execute("SELECT id, user_id FROM reviews").fetchall():
        for uid in rng.sample([u for u in users if u != owner], rng.randint(0, 3)):
            conn.execute("INSERT OR IGNORE INTO review_votes (review_id, user_id) VALUES (?,?)", (rid, uid))
    # --- favoris, alertes de stock, votes de pertinence, messages de contact
    for uid in users:
        for pid in rng.sample(products, 5):
            conn.execute("INSERT OR IGNORE INTO favorites (user_id, product_id) VALUES (?,?)", (uid, pid))
    out = [r["id"] for r in conn.execute("SELECT id FROM products WHERE stock = 0 ORDER BY id")]
    for pid in out[:12]:
        conn.execute("INSERT OR IGNORE INTO stock_alerts (user_id, product_id) VALUES (?,?)", (rng.choice(users), pid))
    for pid in rng.sample(products, 40):
        conn.execute("INSERT OR IGNORE INTO search_feedback (voter, product_id, vote, query_hash) VALUES (?,?,?,?)",
                     ("u%d" % rng.choice(users), pid, rng.choice([1, 1, -1]), "demo%04d" % rng.randint(0, 9999)))
    for subject, msg in [("Question sur la livraison", "Bonjour, livrez-vous à Dakhla ? Merci."), ("Taille", "Comment choisir ma taille pour une robe ?"),
                         ("Retour", "Je souhaite retourner ma commande, que dois-je faire ?")]:
        conn.execute("INSERT INTO contact_messages (name, email, subject, message) VALUES (?,?,?,?)", ("Visiteur", "visiteur@email.ma", subject, msg))
    conn.execute("INSERT OR IGNORE INTO promo_codes (code, percent, active) VALUES ('ETE15', 15, 1)")
    conn.execute("INSERT OR IGNORE INTO promo_codes (code, percent, active) VALUES ('EXPIRE20', 20, 0)")
    conn.commit()
    counts = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in
              ("products", "users", "orders", "reviews", "review_votes", "favorites", "stock_alerts", "search_feedback", "addresses")}
    conn.close()
    log("Données de démo : " + ", ".join("%d %s" % (n, t) for t, n in counts.items()))
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-clothing", action="store_true")
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args()
    from database import init_db, seed_db
    from tools import import_dataset
    init_db.init_db(reset=True)
    seed_db.seed()
    if not a.no_clothing:
        raw = os.path.join(ROOT, "dataset_raw", "clothing")
        if not os.path.exists(os.path.join(raw, "plan.json")):
            sys.exit("Dataset absent : lancez d'abord  python tools/fetch_clothing_dataset.py  (ou utilisez --no-clothing).")
        import_dataset.main(["--clothing", raw, "--replace", "Mode", "--seed", str(a.seed), "--no-index"])
    else:
        import_dataset.fill_missing_colors()
    add_demo(DB_PATH, a.seed)
    from cbir import baseline_engine
    n, missing = baseline_engine.rebuild(DB_PATH)
    print("Vecteurs du moteur de référence : %d produits indexés, %d images illisibles." % (n, len(missing)))


if __name__ == "__main__":
    main()
