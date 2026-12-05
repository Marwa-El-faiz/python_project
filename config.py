"""Configuration et constantes de Vistora (aucune logique Flask ici)."""
import os
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database", "products.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
DATASET_DIR = os.path.join(BASE_DIR, "dataset")
LOG_DIR = os.path.join(BASE_DIR, "logs")

ALLOWED_EXT = {"jpg", "jpeg", "png", "webp"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_MB = 5                      # taille maximale d'une image téléversée
MAX_PIXELS = 25_000_000         # largeur × hauteur maximale (une image « bombe » est petite en Ko mais énorme en mémoire)
MIN_SCORE = 0.50                # seuil absolu par défaut (surchargeable : VISTORA_MIN_SCORE)
THRESHOLD_MODE = "absolute"     # "absolute" (score >= MIN_SCORE) ou "relative" (score >= RELATIVE_RATIO × meilleur score) : VISTORA_THRESHOLD_MODE
RELATIVE_RATIO = 0.80           # surchargeable : VISTORA_RELATIVE_RATIO
PER_PAGE = 24                   # produits par page (catégories et recherche texte)
TOP_K = 24                      # nombre maximal de résultats visuels
LOGIN_MAX_FAILS = 5             # échecs de connexion tolérés par (adresse IP, e-mail)…
LOGIN_MAX_FAILS_IP = 20         # …et par adresse IP seule (contre l'essai d'un mot de passe sur plein de comptes)
LOGIN_WINDOW = 10 * 60          # …pendant cette fenêtre, en secondes
FREE_SHIPPING = 500             # MAD : livraison offerte à partir de ce montant
SHIPPING_FEE = 35               # MAD : livraison standard (offerte dès FREE_SHIPPING)
EXPRESS_FEE = 70                # MAD : livraison express (jamais offerte)
DELIVERY = {"standard": ("Livraison standard", "3 à 5 jours ouvrés"), "express": ("Livraison express", "24 à 48 h")}
ORDER_STATUSES = ["Confirmée", "Préparée", "Expédiée", "Livrée"]      # parcours normal d'une commande (suivi en 4 étapes)
EXTRA_STATUSES = ["Annulée", "Retour demandé", "Retournée"]            # hors parcours : annulation et retours
ALL_STATUSES = ORDER_STATUSES + EXTRA_STATUSES
RETURN_DAYS = 7                 # délai de rétractation / retour après la livraison (loi 31-08, art. 36 : à vérifier sur le texte officiel)
RESET_TOKEN_MINUTES = 30        # durée de validité d'un lien « mot de passe oublié »
PAYMENT_METHODS = {"card": "Carte bancaire (fictive)", "cod": "Paiement à la livraison"}
SIMILAR_K = 4                   # produits « visuellement similaires » sur une fiche produit
COMPARE_MAX = 4                 # produits comparables en même temps
SUGGEST_MAX = 8                 # suggestions de recherche pendant la frappe
RECENT_SEARCHES_MAX = 6
SHOP = {                        # identité affichée dans les mentions légales (valeurs de DÉMONSTRATION, surchargeables : VISTORA_SHOP_*)
    "name": "Vistora (projet pédagogique)", "legal": "Projet étudiant — aucune société immatriculée",
    "address": "Adresse fictive : 1 rue de l'Exemple, Casablanca, Maroc", "phone": "+212 5 00 00 00 00 (numéro fictif)",
    "email": "contact@vistora.example", "whatsapp": "+212 6 00 00 00 00 (numéro fictif)",
}
MA_CITIES = ["Agadir", "Al Hoceïma", "Asilah", "Azrou", "Beni Mellal", "Berkane", "Berrechid", "Casablanca", "Chefchaouen",
             "Dakhla", "El Jadida", "Errachidia", "Essaouira", "Fès", "Guelmim", "Ifrane", "Kénitra", "Khémisset", "Khénifra",
             "Khouribga", "Ksar El Kébir", "Laâyoune", "Larache", "Marrakech", "Meknès", "Mohammédia", "Nador", "Ouarzazate",
             "Oujda", "Rabat", "Safi", "Salé", "Settat", "Sidi Kacem", "Sidi Slimane", "Tanger", "Taza", "Témara", "Tétouan", "Tiznit"]
CATEGORIES = ["Maison", "Mode", "Beauté", "Artisanat", "Électronique", "Jouets"]
CATEGORY_DIRS = {"Maison": "maison", "Mode": "mode", "Beauté": "beaute", "Artisanat": "artisanat",
                 "Électronique": "electronique", "Jouets": "jouets"}      # sous-dossier de dataset/ de chaque catégorie
BADGES = ["Nouveau", "Best-seller"]                                       # étiquettes proposées dans l'espace admin
LOW_STOCK = 5                   # admin : un produit est « stock bas » à partir de cette quantité (rupture comprise)
ADMIN_PER_PAGE = 20             # admin : lignes par page (produits, commandes)
PRODUCT_IMAGE_MAX_SIDE = 1200   # admin : l'image d'un produit est réduite à ce côté maximal (px) avant d'être rangée


def load_dotenv(path=os.path.join(BASE_DIR, ".env")):
    """Lit un fichier .env (KEY=valeur) sans dépendance ; les variables déjà définies restent prioritaires."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def secret_key_from(environ):
    """SECRET_KEY obligatoire en production (VISTORA_ENV=production). En développement, à défaut,
    une clé aléatoire est générée à chaque lancement (les sessions ne survivent pas au redémarrage)."""
    key = environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    if environ.get("VISTORA_ENV", "development") == "production":
        raise RuntimeError("SECRET_KEY manquante : définissez-la dans l'environnement (voir .env.example).")
    return secrets.token_hex(32)


def debug_from(environ):
    return environ.get("VISTORA_DEBUG", "0") == "1"      # désactivé par défaut


def visual_exclude_out_of_stock(environ):
    """Recherche visuelle : écarte les produits en rupture (comme l'onglet Shop de Pinterest). Désactivable : VISTORA_VISUAL_IN_STOCK_ONLY=0."""
    return environ.get("VISTORA_VISUAL_IN_STOCK_ONLY", "1") != "0"


def shop_identity(environ):
    return {k: environ.get("VISTORA_SHOP_" + k.upper(), v) for k, v in SHOP.items()}


def threshold_settings(environ):
    """Réglages du seuil lus dans l'environnement ; une valeur invalide est ignorée (valeur par défaut) et signalée."""
    problems, mode = [], environ.get("VISTORA_THRESHOLD_MODE", THRESHOLD_MODE).strip().lower()
    if mode not in ("absolute", "relative"):
        problems.append("VISTORA_THRESHOLD_MODE=%r inconnu (absolute ou relative)" % mode)
        mode = THRESHOLD_MODE

    def number(name, default):
        raw = environ.get(name)
        if raw is None or not raw.strip():
            return default
        try:
            value = float(raw.replace(",", "."))
            if not 0 <= value <= 1:
                raise ValueError
            return value
        except ValueError:
            problems.append("%s=%r doit être un nombre entre 0 et 1" % (name, raw))
            return default

    return dict(THRESHOLD_MODE=mode, MIN_SCORE=number("VISTORA_MIN_SCORE", MIN_SCORE),
                RELATIVE_RATIO=number("VISTORA_RELATIVE_RATIO", RELATIVE_RATIO)), problems
