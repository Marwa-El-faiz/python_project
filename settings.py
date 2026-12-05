"""Réglages de la boutique modifiables dans l'administration (table `settings`), sans Flask.

Chaque réglage a une valeur par défaut (config.py / variables d'environnement) ; la base ne stocke que les valeurs
changées. `load(conn)` renvoie toujours un dict complet et typé.
"""
import config

# clé -> (libellé, type, défaut, minimum, maximum, aide)
SPEC = {
    "free_shipping": ("Livraison offerte dès (MAD)", float, config.FREE_SHIPPING, 0, 100000, "Montant du panier à partir duquel la livraison standard est offerte."),
    "shipping_fee": ("Frais de livraison standard (MAD)", float, config.SHIPPING_FEE, 0, 5000, ""),
    "express_fee": ("Frais de livraison express (MAD)", float, config.EXPRESS_FEE, 0, 5000, "Jamais offerts."),
    "return_days": ("Délai de retour (jours)", int, config.RETURN_DAYS, 0, 365, "Après la date de livraison."),
    "low_stock": ("Seuil de stock bas", int, config.LOW_STOCK, 0, 1000, "Alerte dans le tableau de bord et la page Stock."),
    "min_score": ("Seuil de score de la recherche par image (mode absolu)", float, config.MIN_SCORE, 0, 1, "Entre 0 et 1."),
    "relative_ratio": ("Seuil relatif de la recherche par image", float, config.RELATIVE_RATIO, 0, 1, "Un résultat est gardé s'il atteint ce ratio du meilleur score."),
    "threshold_mode": ("Mode du seuil de recherche par image", str, config.THRESHOLD_MODE, None, None, "absolute ou relative."),
    "session_minutes": ("Déconnexion automatique de l'administration (minutes)", int, 30, 1, 1440, "Après ce temps d'inactivité."),
}


MONEY = {"free_shipping", "shipping_fee", "express_fee"}


def coerce(key, raw):
    """Convertit et contrôle une valeur saisie. Retourne (valeur, None) ou (None, message d'erreur)."""
    label, kind, _default, lo, hi, _help = SPEC[key]
    raw = str(raw).strip().replace(",", ".")
    if kind is str:
        if raw not in ("absolute", "relative"):
            return None, "%s : « absolute » ou « relative »." % label
        return raw, None
    try:
        value = kind(float(raw)) if kind is int else float(raw)
    except ValueError:
        return None, "%s : nombre attendu." % label
    if kind is int and float(raw) != int(float(raw)):
        return None, "%s : nombre entier attendu." % label
    if not lo <= value <= hi:
        return None, "%s : valeur entre %g et %g." % (label, lo, hi)
    if key in MONEY and value == int(value):
        value = int(value)                  # 700.0 -> 700 (affichage)
    return value, None


def load(conn, defaults=None):
    """Valeurs par défaut (éventuellement remplacées par `defaults`, ex. l'environnement) + valeurs enregistrées
    (une valeur illisible en base est ignorée)."""
    values = {k: spec[2] for k, spec in SPEC.items()}
    values.update(defaults or {})
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    except Exception:                      # base ancienne sans la table : valeurs par défaut
        return values
    for row in rows:
        key, raw = row[0], row[1]
        if key in SPEC:
            value, error = coerce(key, raw)
            if error is None:
                values[key] = value
    return values


def save(conn, key, value):
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, str(value)))
