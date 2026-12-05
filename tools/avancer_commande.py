"""Fait avancer une commande d'un statut (démonstration du suivi) : Confirmée → Préparée → Expédiée → Livrée.

Usage :  python tools/avancer_commande.py <numéro de commande>
         python tools/avancer_commande.py --liste
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import DB_PATH, ORDER_STATUSES  # noqa: E402


def main(argv):
    conn = sqlite3.connect(DB_PATH)
    if argv[:1] == ["--liste"] or not argv:
        for oid, status, total in conn.execute("SELECT id, status, total FROM orders ORDER BY id"):
            print("VIS-%05d  %-10s %s MAD" % (oid, status, total))
        return
    oid = int(argv[0].replace("VIS-", ""))
    row = conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()
    if not row:
        raise SystemExit("Commande introuvable.")
    i = ORDER_STATUSES.index(row[0]) if row[0] in ORDER_STATUSES else 0
    if i + 1 >= len(ORDER_STATUSES):
        raise SystemExit("Cette commande est déjà livrée.")
    conn.execute("UPDATE orders SET status = ? WHERE id = ?", (ORDER_STATUSES[i + 1], oid))
    conn.commit()
    print("Commande VIS-%05d : %s → %s" % (oid, row[0], ORDER_STATUSES[i + 1]))


if __name__ == "__main__":
    main(sys.argv[1:])
