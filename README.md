# Vistora — e-commerce avec recherche d'articles par image (CBIR)

Mini-projet *Python pour les sciences de données* 2026–2027 — Marwa (application web & base de données) et Meriem Jamili (IA & moteur CBIR).

**Lancement rapide :** Windows : double-clic sur `lancer.bat` · Linux/macOS : `bash lancer.sh`. Puis http://127.0.0.1:5000. (Les commandes ci-dessous font la même chose à la main.)

## Installation (Windows, PowerShell)

**Python recommandé : 3.13** (version avec laquelle les dépendances épinglées ont été installées et les tests exécutés dans un environnement vierge ; 3.11 et 3.12 devraient convenir mais n'ont pas été vérifiées).
Les versions de `requirements.txt` sont épinglées : ne les modifiez pas sans relancer les tests.

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env      # puis ajustez les variables (voir ci-dessous)
python database/migrate.py       # met à jour une base existante (idempotent)
python app.py
```

Ouvrir http://127.0.0.1:5000

### Variables d'environnement (fichier `.env`, jamais commité)

| Variable | Rôle |
|---|---|
| `VISTORA_ENV` | `development` (défaut) ou `production`. En production, `SECRET_KEY` est obligatoire. |
| `SECRET_KEY` | Clé de signature des sessions. En développement, si vide, une clé aléatoire est créée à chaque lancement. |
| `VISTORA_DEBUG` | `1` active le mode debug Flask (rechargement + débogueur) ; désactivé par défaut. Jamais en production. |
| `VISTORA_COOKIE_SECURE` | `1` si le site est servi en HTTPS. |

Les erreurs sont journalisées dans `logs/vistora.log` (rotation automatique).

### Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest        # 224 tests
```

**La base de données n'est pas incluse dans ce zip** (`database/products.db` est créée à la première installation, vide). Création, puis ajout facultatif des 18 produits d'exemple :

```powershell
python database/init_db.py
python database/migrate.py
python tools/make_placeholders.py   # images d'exemple (placeholders)
python database/seed_db.py
```

**Comptes de test** : `yasmine@email.ma` / `vistora123` (cliente) — `admin@vistora.ma` / `admin123` (admin).
**Code promo** : `BIENVENUE10` (−10 %).
**Démo du suivi de commande** : `python tools/avancer_commande.py <numéro>` fait passer la commande au statut suivant (Confirmée → Préparée → Expédiée → Livrée).

## Structure

| Fichier / dossier | Rôle |
|---|---|
| `app.py` | Création de l'application Flask (`create_app`) — rien d'autre |
| `config.py` | Constantes (seuils, limites, catégories) et lecture de l'environnement |
| `db.py` | Connexion SQLite et requêtes sur les produits |
| `validators.py` | Validation des images téléversées |
| `core.py` | Filtres Jinja, jeton CSRF, variables de template, pages d'erreur, journal |
| `blueprints/` | `catalog` (accueil, fiches, avis, favoris), `search`, `cart`, `orders` (checkout simulé, commandes, suivi), `pages` (aide, livraison, conditions), `auth`, `admin` (espace administrateur) |
| `checkout.py` | Totaux et enregistrement atomique d'une commande (stock décrémenté en une transaction) |
| `cbir/cbir_engine.py` | Moteur CBIR — **bouchon provisoire**, à remplacer par celui de Meriem |
| `database/init_db.py`, `seed_db.py` | Création des 9 tables et catalogue d'exemple |
| `tools/evaluate_cbir.py` | Évaluation du moteur : Precision@K, MRR, confusions, seuil proposé (voir « Évaluer le moteur ») |
| `eval/queries/` | Photos de requête pour l'évaluation, rangées par catégorie (à remplir) |
| `dataset/` | Images du catalogue, par catégorie (**placeholders** à remplacer par de vraies photos) |
| `features/` | Vecteurs pré-calculés (`product_vectors.npy`) — côté Meriem |
| `templates/` | Pages HTML (Jinja) du design Vistora |
| `static/css/style.css` | CSS du design officiel (Figma) ; `app.css` = compléments |
| `static/js/app.js` | Aperçu d'image, favoris, panier, filtres, compte à rebours |

## Contrat d'intégration avec le moteur CBIR

Répartition (cahier des charges) : **Meriem** développe le moteur (modèle, extraction, similarité, tests de pertinence) ; **Marwa** développe l'application web et la base de données et ne modifie pas le cœur du moteur. Le seul point de raccord est `cbir/cbir_engine.py` (aujourd'hui un **bouchon**).

```python
search_similar(image_path, top_k=10)  ->  [(product_id, similarity_score), ...]     # OBLIGATOIRE
```
Liste triée du plus similaire au moins similaire, au plus `top_k` éléments, `product_id` = id de la table `products`, score entre 0 et 1. Flask ne fait qu'appeler cette fonction : remplacer le contenu de `cbir/cbir_engine.py` suffit.

Extension **proposée** (facultative, à valider avec Meriem ; Flask ne l'appelle pas encore, seul le bouchon l'implémente) :

```python
index_product(product_id, image_path)   # calcule et enregistre le vecteur de ce produit
remove_product(product_id)              # retire son vecteur (True s'il existait)
```
Les vecteurs sont toujours associés au `product_id`, jamais à l'ordre des lignes de la base.
Le contrat est testé par `tests/test_cbir_contract.py` ; ces tests peuvent être relancés tels quels sur le vrai moteur.

### Moteur CBIR : chargement du modèle (A9)
Le modèle doit être chargé **une seule fois** par processus (à l'import du module ou au premier appel), jamais à chaque recherche. Le rechargeur automatique de Flask (`VISTORA_DEBUG=1`) relance le programme à chaque modification de fichier et recharge donc le modèle : `python app.py` le coupe automatiquement quand le vrai moteur est branché. Pour cela, **Meriem retire `IS_STUB = True`** de son fichier (ou le met à `False`) ; sans cette ligne, le rechargeur est coupé par prudence.

### Seuil d'affichage des résultats (A7)
Deux modes, réglables dans `.env` (voir `.env.example`) :

| Mode | Règle | Variables |
|---|---|---|
| `absolute` (défaut) | garde les produits dont le score ≥ seuil | `VISTORA_MIN_SCORE` (0,50 par défaut) |
| `relative` | garde les produits dont le score ≥ ratio × meilleur score de la recherche | `VISTORA_RELATIVE_RATIO` (0,80 par défaut) |

Le seuil actuel (0,50) est arbitraire. **Calibrer avec le vrai moteur** (à faire ensemble) : lancer ~20 photos de requête dont la bonne catégorie est connue, noter les scores des bons et des mauvais résultats, puis placer le seuil absolu entre les deux groupes ; si les scores varient beaucoup d'une photo à l'autre, préférer le mode relatif. Un score est une proximité entre vecteurs, pas une probabilité : l'interface affiche « Similarité 94 % ».

## Évaluer le moteur CBIR et calibrer le seuil

`tools/evaluate_cbir.py` fonctionne avec n'importe quel moteur respectant le contrat (le bouchon comme celui de Meriem) :

```powershell
python tools/evaluate_cbir.py --self                      # test rapide : chaque image du catalogue sert de requête
python tools/evaluate_cbir.py --queries eval/queries --out eval/rapport.md --json eval/resultats.json
```

- **Vrai test** : placer ~20 photos *différentes de celles du catalogue* (téléphone, autre source) dans `eval/queries/<catégorie>/` (`maison`, `mode`, `beaute`, `artisanat`, `electronique`, `jouets`). Le dossier donne la catégorie attendue : un résultat est « bon » s'il est de cette catégorie.
- **Rapport** : Precision@1/3/5, bonne catégorie en 1re position, MRR, détail par catégorie, liste des confusions (requêtes dont le 1er résultat est d'une autre catégorie) et **seuil proposé** pour `VISTORA_MIN_SCORE` (mode absolu) ou `VISTORA_RELATIVE_RATIO` (mode relatif), choisi pour privilégier la précision (score F0,5). À recopier dans `.env`, puis à vérifier à l'œil.
- Avec le **bouchon** (résultats aléatoires) le rapport l'indique et les chiffres ne valent rien. Le mode `--self` est optimiste et plafonné (une catégorie de 3 produits n'a que 2 bons résultats possibles).
- « Bon résultat = même catégorie » est une mesure grossière : deux objets de catégories différentes peuvent se ressembler visuellement (limite à discuter dans le rapport).

## Recadrage de la photo

Dans la fenêtre « Votre photo », un cadre doré se déplace et se redimensionne par ses coins (souris ou doigt). Si l'image est recadrée, seul le morceau choisi (JPEG, 1600 px au plus) est envoyé au serveur ; sinon c'est le fichier d'origine. « Image entière » remet le cadre à zéro. La miniature affichée sur la page de résultats est celle de la zone cadrée. Le serveur revérifie le fichier comme toujours.

## Espace administrateur (`/admin`)

Réservé aux comptes `is_admin` (compte de test `admin@vistora.ma`) : un visiteur est renvoyé vers la connexion, un client ordinaire reçoit une erreur 403. Lien « Espace admin » dans *Mon compte*.

| Page | Fonctions |
|---|---|
| Tableau de bord | produits, commandes, chiffre d'affaires, clients, codes actifs ; commandes par statut ; produits en **stock bas** (≤ `LOW_STOCK` = 5, rupture comprise) ; 5 dernières commandes |
| Produits | liste paginée avec recherche ; création, modification, suppression ; photo obligatoire à la création |
| Commandes | liste filtrable par statut ; détail (client, adresse, articles) ; bouton pour passer au statut suivant (une étape à la fois, jamais en arrière) |
| Codes promo | création (3 à 20 caractères A-Z/0-9, 1 à 90 %), activation/désactivation, suppression si jamais utilisé |

**Synchronisation avec le moteur CBIR (la « mise à jour automatique des vecteurs » du sujet).** À la création d'un produit, ou quand sa photo est remplacée, Flask appelle `cbir_engine.index_product(product_id, chemin_disque_de_l_image)` ; à la suppression, `cbir_engine.remove_product(product_id)`. Ce sont les deux fonctions facultatives du contrat (voir plus haut) : **Meriem doit les implémenter** dans son moteur. Si elles manquent ou échouent, le produit est quand même enregistré et l'administrateur voit un avertissement (détail dans `logs/vistora.log`). La recherche visuelle ne trouvera ce produit qu'une fois son vecteur calculé.

Règles à connaître :
- La photo est vérifiée côté serveur (mêmes contrôles que la recherche), réduite à 1200 px, ré-encodée en JPEG et rangée dans `dataset/<catégorie>/` ; l'ancienne photo est supprimée si plus aucun produit ne l'utilise (et jamais en dehors de `dataset/`).
- Un produit **déjà commandé ne peut pas être supprimé** (l'historique des commandes en a besoin) : mettre son stock à 0. Sa suppression emporte sinon favoris, paniers et avis.
- Vente flash : la date de fin (heure UTC) demande un ancien prix ; le stock au moment où l'offre est programmée devient le stock de départ qui sert au « % vendus ».
- Pas d'annulation de commande dans cette version (elle demanderait de remettre le stock).
- Les actions de l'administrateur sont journalisées dans `logs/vistora.log`.

## Sécurité et robustesse (EF-05)

- Image : extension, taille (5 Mo), contenu réellement image (Pillow) vérifiés **côté serveur** ; l'image est ré-encodée puis **supprimée** après la recherche (jamais conservée).
- Jeton CSRF sur tous les formulaires POST, mots de passe hachés, redirections `next` limitées au site.
- Cas gérés : fichier invalide, trop lourd, catalogue vide, aucun résultat, moteur CBIR en panne.

## Reste à faire

Vraies images du catalogue (avec leur provenance), intégration du vrai moteur CBIR (dont `index_product` / `remove_product`), photos de requête dans `eval/queries/` puis calibrage du seuil avec `tools/evaluate_cbir.py`, rapport et démonstration.

## Sources externes

Design : maquette Figma Make « Vistora » (image du hero incluse). Images du catalogue : placeholders générés — à remplacer et à citer dans le rapport.

---
## Version 2 : jeu de données réel et nouvelles fonctions

```
pip install -r requirements.txt
python tools/build_demo.py          # base de démonstration complète (déterministe) — la base livrée est déjà construite
python app.py                       # http://127.0.0.1:5000
python -m pytest -q                 # 277 tests
```
- **Dataset** : 1 188 photos réelles de vêtements (clothing-dataset) + 130 photos d'évaluation hors catalogue : voir `SOURCES.md`.
  Pour re-télécharger : `python tools/fetch_clothing_dataset.py`. Autres catégories : `python tools/import_dataset.py --folder …`.
- **Moteur CBIR** : `VISTORA_ENGINE=baseline` (défaut, moteur de référence) ou `cbir_engine` (fichier de Meriem). Après un changement de
  catalogue : `python -c "from cbir import baseline_engine as b; print(b.rebuild())"`. Évaluation : `docs/evaluation.md`.
- **Comptes** : admin@vistora.ma / admin123 ; yasmine@email.ma, salma@email.ma, client01..12@email.ma / vistora123.
- **Détail de ce qui est fait et pas fait** : `docs/IMPLEMENTATION.md`.
- Mot de passe oublié : aucun e-mail n'est envoyé, le lien est dans `logs/vistora.log` (ou à l'écran avec `VISTORA_SHOW_RESET_LINK=1`).

## Espace administration (v3)
Connectez-vous avec `admin@vistora.ma / admin123` (super-administrateur) ou `gestionnaire@vistora.ma / gestion123` : vous arrivez sur `/admin`.
Voir `docs/IMPLEMENTATION.md` (section v3). Base existante : `python database/migrate.py`.

## Données de démonstration pour l'administration

Les graphiques de l'administration ont besoin de volume. Le script `tools/seed_demo_analytics.py` génère, ancrées sur la date du jour
(graine fixe, donc reproductibles) : ≈ 1 800 commandes sur 12 mois (saisonnalité, pic vendredi–dimanche, pics 12–14 h et 20–23 h, croissance),
des clients, ≈ 3 000 recherches par image sur 90 jours avec leurs mesures et des votes (avec rang), des mouvements de stock, des avis,
des messages et un journal d'activité.

```powershell
python tools/seed_demo_analytics.py                 # génère (sans effet si déjà présentes)
python tools/seed_demo_analytics.py --reset-demo    # supprime puis régénère
python tools/seed_demo_analytics.py --remove-demo   # supprime seulement les données de démo
python tools/seed_demo_analytics.py --seed 7 --orders 2200 --searches 3000
lancer.bat --demo                                   # (Linux/macOS : bash lancer.sh --demo) lance l'application après avoir généré la démo
```

Les lignes de démo sont repérées (e-mails `@demo.vistora.ma`, `admin_note = '[demo]'`, recherches `q = '[demo]'`…) : les vraies données ne sont
jamais modifiées. Les comptes de démo ne peuvent pas se connecter. Les mouvements de stock de démo sont illustratifs : ils ne modifient pas le stock réel.



## Espace administrateur (refonte)
* Démarrage : `pip install -r requirements.txt` (facultatif : `pip install openpyxl` pour les exports XLSX), `python database/migrate.py`, `python app.py`, puis http://localhost:5000/admin (compte de démonstration : `admin@vistora.ma` / `admin123`).
* Données de démonstration (graphiques remplis) : `python tools/seed_demo_analytics.py` ; les retirer : `python tools/seed_demo_analytics.py --remove-demo`.
* Tests : `python -m pytest -q`.
* Détail de ce qui est fait ou non : `docs/ADMIN_CHANGELOG.md` ; schéma des API JSON : `docs/ADMIN_API.md`.
