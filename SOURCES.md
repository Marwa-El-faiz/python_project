# Sources des données

## Photos de produits (catégorie Mode)
- **clothing-dataset** — Alexey Grigorev, https://github.com/alexeygrigorev/clothing-dataset (photos réelles de vêtements, étiquetées).
  Échantillon déterministe (graine 2026) téléchargé par `tools/fetch_clothing_dataset.py` : 13 types de vêtements, 1 188 photos
  dans le catalogue (`dataset/mode/`) et 130 photos **mises de côté** (10 par type) dans `eval/queries/mode/<type>/`, jamais présentes dans le catalogue.
  Images redimensionnées à 450 px au plus (JPEG q72, pour garder un zip léger). **Vérifiez la licence du dépôt d'origine avant toute diffusion** et citez-le dans le rapport.

## Données simulées
Noms de modèles, marques (inventées), prix, stocks, étiquettes « Nouveau » / « Best-seller », ventes flash, avis, commandes, clients :
générés par `tools/import_dataset.py` et `tools/build_demo.py` (déterministes). Ils ne viennent d'aucune source réelle.
La couleur dominante est calculée sur la photo (`colors.py`, heuristique).

## Autres catégories (Maison, Beauté, Artisanat, Électronique, Jouets)
Elles gardent les 15 produits du catalogue de base, dont **les images sont fictives (générées)**. L'environnement de développement ne
permettait de télécharger que depuis GitHub/PyPI : aucun jeu de photos réelles de ces catégories n'a pu être récupéré.
Pour les remplacer par de vraies photos : rangez un jeu (ex. Kaggle) en `MON_DOSSIER/<Catégorie>/<Sous-catégorie>/photo.jpg` puis
`python tools/import_dataset.py --folder MON_DOSSIER --queries-per-class 10 --replace Maison,Électronique` (voir l'en-tête du script).
