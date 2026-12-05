# API JSON de l'administration

Réponses : `{"ok": true, "data": ..., "generated_at": "AAAA-MM-JJTHH:MM:SSZ"}` ou `{"ok": false, "error": "..."}`, toujours `Cache-Control: no-store`.
Accès : administrateurs uniquement (visiteur -> connexion, client -> 403).

## GET /admin/api/analytics/sales
Paramètres (tous facultatifs, toute autre valeur -> 400) : `range` 7|30|90|365 (défaut 30), `compare` none|prev|year (défaut none),
`granularity` day|week|month (défaut day). Limite : 120 requêtes/min par administrateur (429 au-delà).

`data.trend` :
| Champ | Contenu |
|---|---|
| `granularity`, `range` | regroupement ; `{from, to, days}` |
| `labels` | dates ISO = premier jour de chaque seau (jour, lundi, 1er du mois ; seau partiel ramené au début de la période) |
| `series` | `[{key: revenue\|orders, label, unit, values}]`, alignées sur `labels`, zéros compris |
| `compare` | `{mode, from, to}` ou `null` |
| `compare_series` | même forme + `labels` propres à la comparaison (`null` si absent de la base) ; points manquants = `null` |
| `totals` | `revenue`, `orders`, `basket` (+ `compare_*`, `delta_revenue_pct`, `delta_orders_pct` ; `null` si référence nulle) |

CA = commandes ni annulées ni retournées (`analytics.VALID`), dates en UTC.

## GET /admin/api/dashboard
Paramètres (facultatifs, autre valeur -> 400) : `range` 1|7|30|90|365 (défaut 30), `compare` none|prev|year (défaut none). Limite : 90 requêtes/min.
La page `/admin/?range=30&compare=prev` est rendue côté serveur avec exactement ces données ; le navigateur les actualise ensuite (bouton, toutes les 60 s).

`data` :
| Champ | Contenu |
|---|---|
| `range`, `compare` | `{from, to, days}` ; `{mode, from, to}` ou `null` |
| `kpis` | 8 cartes : `key, label, help, kind (mad\|int\|pct), value, display, delta, delta_text, tone (good\|bad\|neutral), has_compare, compare_display, spark` |
| `statuses` | `[{status, count, url}]` commandes créées sur la période (le clic mène à la liste filtrée) |
| `top` | 5 meilleurs produits : `name, qty, revenue, url` |
| `alerts` | `[{key, count, text, url, priority (high\|normal)}]` |
| `recent` | 8 dernières commandes : `id, ref, name, status, total, ago, url` |

Formules : conversion = clients ayant commandé ÷ clients inscrits à la fin de la période (les visites ne sont pas mesurées) ; annulations = (annulées + retours) ÷ commandes ;
satisfaction = votes « pertinent » ÷ votes. Delta : % pour montants et compteurs, **points** pour les taux ; « n/d » si la référence est nulle ou absente ; le ton « bad » est inversé
pour les annulations (une hausse est défavorable). `display` et `delta_text` sont formatés par le serveur (espaces insécables, « MAD »). `spark` : tracé SVG (viewBox 96×28), ≤ 30 points, vide si < 2 points.

## GET /admin/api/image-search
Paramètres (facultatifs, autre valeur -> 400) : `range` 7|30|90|365 (défaut 30), `compare` none|prev|year (défaut none). Limite : 90 requêtes/min.
La page `/admin/image-search?range=30&compare=prev` est rendue côté serveur avec exactement ces données ; le navigateur les actualise ensuite (bouton, toutes les 60 s).

`data` :
| Champ | Contenu |
|---|---|
| `range`, `compare`, `has_data` | `{from, to, days}` ; `{mode, from, to}` ou `null` ; `false` s'il n'y a aucune recherche |
| `kpis` | 6 cartes, même forme que le tableau de bord : `searches, empty_rate, median_ms, top_score, satisfaction, precision1` (`kind` : int, pct ou ms) |
| `trend` | `granularity` (day ≤ 90 j, week au-delà), `labels`, `series` `[{key: searches\|empty, label, values}]`, `compare` `{label, labels, values}` ou `null` |
| `scores` | `bins` (10 tranches `{label, from, to, count}` du meilleur score de chaque recherche), `threshold` `{mode, value, ratio}` (réglage actuel ; `value` seulement en mode absolu), `below_threshold` |
| `latency` | `count, p50, p95, max` (ms), `p50_display, p95_display`, `buckets` `[{label, count}]` |
| `sources`, `categories`, `engines` | `[{key, label, count, share, display}]` (part en %) ; catégorie = celle du 1er résultat affiché |
| `precision` | par position 1 à 8 : `{rank, up, down, votes, thin, value, display}` ; `thin` = moins de 5 votes |
| `bad` | produits mal notés de la période (au moins 2 votes, majorité négative) : `{id, name, up, down, url}` |
| `found` | 8 produits les plus affichés dans les 5 premières positions : `{id, name, count, up, down, satisfaction, url}` |
| `totals` | `searches, votes, up, down` |

Définitions : « sans résultat » = aucun produit affiché (moteur vide ou tout sous le seuil) ÷ recherches ; durée médiane = médiane des durées mesurées côté serveur ; similarité = moyenne du meilleur
score avant seuil ; satisfaction = votes « pertinent » ÷ votes ; précision@1 = idem sur les votes du résultat en position 1 (les anciens votes sans rang sont ignorés). Les aperçus des
administrateurs ne sont jamais enregistrés, donc jamais comptés. Delta : % pour durées et compteurs, **points** pour les taux ; le ton est inversé pour « sans résultat » et la durée.

## GET /admin/api/export/<jeu>
Télécharge un fichier (pas du JSON). Jeux : `sales` (ventes par jour), `products`, `categories`, `cities`, `payments`, `image_searches` (recherches par image par jour), `image_votes` (votes par produit).
Paramètres : `format` csv|xlsx (défaut csv), `range` 0|1|7|30|90|365 (défaut 30 ; 0 = depuis la première commande). Limite : 30 exports/min.
Erreurs en JSON : 400 paramètre invalide, 404 jeu inconnu, 429 débit, 501 XLSX demandé sans `openpyxl`.

* CSV : UTF-8 **avec BOM**, séparateur « ; » (réglage `export_separator` : « ; », « , » ou tabulation), en-têtes français, montants sans symbole (colonne « Devise »),
  décimale « , » avec « ; », envoi **en flux** par paquets de 500 lignes. Les cellules texte commençant par `= + - @` sont préfixées d'une apostrophe (injection de formules).
* XLSX : facultatif, `pip install openpyxl` (aucune dépendance obligatoire ajoutée) ; le menu ne propose XLSX que si le paquet est présent.
* Nom : `ventes-par-jour_2026-10-29_2026-11-27.csv`. Chaque export écrit « Export CSV « … » du jj/mm/aaaa au jj/mm/aaaa » dans le journal d'activité.

## Composant `export_menu` (templates/admin/_ui.html)
`{% from "admin/_ui.html" import export_menu with context %}` puis `{{ export_menu(datasets=[('sales', 'Ventes par jour')], range=days, context='…') }}`.
`links=[(libellé, url)]` reprend les exports CSV existants d'une page (mêmes filtres) ; `follow_range=True` suit `?range=` de l'URL ; `print=True` ajoute « PDF (imprimer) ».
Menu accessible (`role="menu"`, flèches, Début/Fin, Échap), bouton en chargement pendant la génération, toast « Export prêt — nom.csv » ou erreur avec « Réessayer ».

## GET /admin/api/analytics/<section> : page Analytique (5 onglets)
Sections : `sales-detail`, `products`, `clients`, `geo`, `ops` (calculs dans `analytics_deep.py`, fonctions pures). `sales` reste la courbe légère du tableau de bord (`{"trend": …}`).
Paramètres (autre valeur -> 400) : `range` 7|30|90|365 (défaut 30), `compare` none|prev|year, `granularity` day|week|month, `category` (onglet Produits : nom exact d'une catégorie existante).
Limite : 120 requêtes/min. Dates et heures en UTC, montants en MAD, CA = commandes ni annulées ni retournées. Une mesure absente vaut `null`, jamais une valeur inventée.

| Section | Contenu |
|---|---|
| `sales-detail` | `trend` (schéma de `sales_trend`), `moving_average` (7 points), `peaks` (écart ≥ 40 % à la moyenne des 7 points précédents : index, kind, pct, text), `waterfall` (brut, remises, livraison, net), `forecast` (30 jours : values/low/high + `history`, `method` ; `available: false` + `reason` sous 28 jours d'historique), `heatmap` (grille 7 × 24, lundi d'abord) |
| `products` | `top`, `flop`, `pareto` (points + classes A ≤ 80 %, B ≤ 95 %, C), `unsold`, `risers`/`fallers` (vs période précédente de même durée), `categories` (CA, part, évolution ; jamais filtré), `promos`, `notes` |
| `clients` | `kpis` (textes formatés serveur), `new_vs_returning`, `rfm` (matrice récence × fréquence + segments + règle de calcul), `cohorts` (12 mois × M0…M+5), `top_customers` |
| `geo` | `cities` (top 10 par CA), `payments`, `delivery` (standard/express : part, délai moyen) |
| `ops` | `lifecycle` (heures entre statuts), `delivery_time` (histogramme), `on_time` (objectifs internes 5 j standard / 2 j express), `cancellations` (taux par période + motifs), `blocked` (Confirmée/Préparée > 3 j, Expédiée > 7 j) |

Prévision : tendance linéaire du CA quotidien désaisonnalisé (facteurs par jour de semaine) sur 90 jours au plus, prolongée de 30 jours ; bande = ±1,96 écart-type des écarts observés. Estimation indicative.
Limites assumées : marge brute (pas de prix de revient en base), carte du Maroc, treemap (remplacé par un donut + tableau), conversion issue de la recherche image.
