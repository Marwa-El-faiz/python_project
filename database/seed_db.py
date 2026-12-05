"""Remplit la base avec un catalogue d'exemple, deux comptes et un code promo.

Usage : python database/seed_db.py
Les images d'exemple sont des PLACEHOLDERS (tools/make_placeholders.py).
Remplacez-les par de vraies photos (dataset/<categorie>/...) avant de tester le CBIR,
et notez leur provenance pour le rapport.
"""
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
DB_PATH = os.path.join(BASE, "products.db")

# (nom, catégorie, prix, ancien prix, marque, stock, badge, % vendus, fichier image, description)
PRODUCTS = [
    ("Babouches en cuir", "Artisanat", 189, 249, "Maison Zayna", 3, "", 82, "artisanat/babouches.jpg", "Une paire façonnée à la main dans un cuir souple soigneusement sélectionné."),
    ("Théière en laiton", "Artisanat", 240, None, "Cuivre de Fès", 14, "Best-seller", 0, "artisanat/theiere.jpg", "Théière gravée à la main, parfaite pour le thé à la menthe."),
    ("Tapis berbère", "Artisanat", 1200, 1450, "Atelier Azrou", 4, "", 64, "artisanat/tapis.jpg", "Tapis tissé en laine aux motifs losangés traditionnels."),
    ("Plaid Beni", "Maison", 380, 460, "Dar Anir", 11, "", 71, "maison/plaid.jpg", "Plaid en laine épais, doux et chaud pour les soirées fraîches."),
    ("Lampe de bureau", "Maison", 180, None, "Atelier Noor", 20, "Nouveau", 0, "maison/lampe.jpg", "Lampe LED à bras articulé, lumière chaude réglable."),
    ("Vase en céramique", "Maison", 120, None, "Poterie de Safi", 7, "", 0, "maison/vase.jpg", "Vase émaillé fait main, chaque pièce est unique."),
    ("Sac Atlas tressé", "Mode", 290, None, "Atelier Tifinagh", 9, "Nouveau", 0, "mode/sac.jpg", "Sac en fibres tressées, doublure en coton."),
    ("Robe d'été", "Mode", 250, 320, "Maison Lalla", 12, "", 58, "mode/robe.jpg", "Robe légère en coton, coupe fluide."),
    ("Veste en jean", "Mode", 320, None, "Denim Casa", 8, "", 0, "mode/veste.jpg", "Veste en jean classique, coupe droite."),
    ("Huile d'argan pure", "Beauté", 95, None, "Coopérative Tamri", 40, "Best-seller", 0, "beaute/argan.jpg", "Huile d'argan 100 % pure pour la peau et les cheveux."),
    ("Savon noir beldi", "Beauté", 45, None, "Hammam Dar", 60, "", 0, "beaute/savon.jpg", "Savon noir traditionnel pour le hammam."),
    ("Eau de rose", "Beauté", 70, 85, "Vallée des Roses", 25, "", 67, "beaute/eau_rose.jpg", "Eau de rose de Kelaat M'Gouna, tonique et apaisante."),
    ("Appareil photo numérique", "Électronique", 4500, 4900, "Canon", 5, "", 75, "electronique/camera.jpg", "Appareil photo numérique, capteur 24 Mpx."),
    ("Casque audio sans fil", "Électronique", 600, 750, "Sony", 15, "", 60, "electronique/casque.jpg", "Casque Bluetooth à réduction de bruit, 30 h d'autonomie."),
    ("Enceinte portable", "Électronique", 450, None, "JBL", 18, "Nouveau", 0, "electronique/enceinte.jpg", "Enceinte Bluetooth étanche."),
    ("Peluche lapin", "Jouets", 85, None, "Petit Nuage", 30, "", 0, "jouets/peluche.jpg", "Peluche douce, lavable en machine."),
    ("Puzzle en bois", "Jouets", 110, None, "Boîte à Jeux", 22, "", 0, "jouets/puzzle.jpg", "Puzzle 60 pièces en bois, à partir de 4 ans."),
    ("Voiture en bois", "Jouets", 95, 120, "Boîte à Jeux", 16, "", 52, "jouets/voiture.jpg", "Petite voiture en bois peinte à la main."),
]

REVIEWS = [  # (index produit 1..n, utilisateur, note, titre, commentaire)
    (1, 2, 5, "Très belle qualité", "Souples dès le premier jour et encore plus belles en vrai."),
    (1, 3, 4, "Jolies et confortables", "Taille un peu grande, sinon parfaites."),
    (2, 2, 5, "Magnifique", "Le gravage est superbe, elle fait le service parfaitement."),
    (4, 2, 5, "Très doux", "Chaud et agréable, les couleurs sont belles."),
    (10, 3, 5, "Excellent", "Texture légère, odeur discrète."),
    (13, 2, 4, "Bon rapport qualité/prix", "Photos nettes, prise en main facile."),
]


def seed():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    cur = conn.cursor()
    if cur.execute("SELECT COUNT(*) FROM products").fetchone()[0] > 0:
        print("Le catalogue contient déjà des produits : rien n'a été ajouté.")
        print("(Pour repartir de zéro : python database/init_db.py --reset)")
        return

    flash_end = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")   # offre de démonstration : 7 jours
    for name, cat, price, old, brand, stock, badge, sold, img, desc in PRODUCTS:
        # B10 : « sold » sert à fixer le stock de départ de l'offre ; le % affiché sera ensuite calculé sur le stock réel
        flash_stock = round(stock * 100 / (100 - sold)) if (old and sold) else 0
        path = "dataset/" + img
        if not os.path.exists(os.path.join(ROOT, path)):
            print("  ! image manquante :", path)
        cur.execute(
            "INSERT INTO products (name, category, price, old_price, image_path, brand, description, stock, badge,"
            " sold_percent, flash_stock, flash_end) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, cat, price, old, path, brand, desc, stock, badge or None, sold,
             flash_stock, flash_end if flash_stock else None),
        )

    cur.executemany(
        "INSERT INTO users (name, email, password_hash, is_admin) VALUES (?,?,?,?)",
        [
            ("Administrateur", "admin@vistora.ma", generate_password_hash("admin123"), 1),
            ("Yasmine El Mansouri", "yasmine@email.ma", generate_password_hash("vistora123"), 0),
            ("Salma B.", "salma@email.ma", generate_password_hash("vistora123"), 0),
        ],
    )
    cur.executemany(
        "INSERT INTO reviews (product_id, user_id, rating, title, comment) VALUES (?,?,?,?,?)", REVIEWS
    )
    cur.execute("INSERT INTO promo_codes (code, percent) VALUES ('BIENVENUE10', 10)")
    conn.commit()
    conn.close()
    print(len(PRODUCTS), "produits ajoutés.")
    print("Comptes de test : admin@vistora.ma / admin123   et   yasmine@email.ma / vistora123")
    print("Code promo : BIENVENUE10 (-10 %)")


if __name__ == "__main__":
    seed()
