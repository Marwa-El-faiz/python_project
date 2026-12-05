# Évaluation du moteur CBIR de référence (baseline)

Moteur : `cbir/baseline_engine.py` — descripteur classique (contours en grille 6×6 × 8 orientations, silhouette 14×14, histogramme HSV),
similarité cosinus. **Ce n'est pas le moteur de Meriem** : c'est la référence à battre. Catalogue : 1 203 produits (1 188 vêtements réels).
Photos en 450 px max (JPEG q72). Requêtes : **130 photos réelles absentes du catalogue** (10 par type de vêtement), `eval/queries/mode/`.

Réglage : poids des 3 blocs et finesse de la grille choisis en comparant quelques configurations en *leave-one-out* sur le catalogue ;
les résultats sur les requêtes ont aussi été affichés pendant ces essais (le réglage n'est donc pas strictement « à l'aveugle »).

## Niveau sous-catégorie (le test exigeant : 13 types, hasard ≈ 8 %)
| Mesure | Valeur |
|---|---|
| Precision@1 | 37 % |
| Precision@3 | 35 % |
| Precision@5 | 33 % |
| MRR | 0,54 |

Meilleurs types : Chaussures (P@1 70 %), Robes / Pantalons / Polos / Shorts (50 %). Les plus confondus : Blazers (0 %),
Sweats à capuche et Vestes (20 %) — des silhouettes proches que des contours et une silhouette globale ne séparent pas.

## Niveau catégorie
100 % — **sans valeur** : 99 % du catalogue est en Mode et toutes les requêtes sont en Mode. Ce niveau ne devient informatif
qu'avec de vraies photos dans les autres catégories (voir SOURCES.md).

## Reproduire
```
python tools/evaluate_cbir.py --queries eval/queries --level subcategory --top-k 10 --out docs/eval_sous_categories.md
```
Rapports complets : `docs/eval_sous_categories.txt`, `docs/eval_categorie.txt` (confusions détaillées).

## Seuil d'affichage
Les scores du moteur de référence vont de 0,65 à 0,90 en tête : le seuil absolu par défaut (0,50) ne filtre rien. Pour ce moteur,
préférer `VISTORA_THRESHOLD_MODE=relative`. Le seuil se recalibre avec le moteur de Meriem (voir README).
