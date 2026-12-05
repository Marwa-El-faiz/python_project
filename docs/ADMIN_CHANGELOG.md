# Refonte de l'espace administrateur : journal des modifications

Version fusionnée avec `vistora-complet-v3` : 506 tests verts (`python -m pytest -q`), migration idempotente (`python database/migrate.py`),
parcours de toutes les pages et API admin vérifié sur des données de démonstration (1 771 commandes, réponses < 30 ms).

## Fait (tâches 1 à 10)
Design system et mode sombre · icônes SVG sans emoji · menu latéral dynamique (réductible, groupes, badges, palette Ctrl+K) · Chart.js local (aucun CDN) ·
tableau de bord (8 KPI avec delta et sparkline, comparaison de périodes, actualisation automatique) · composant d'export (CSV en flux avec BOM, XLSX facultatif, journalisé) ·
page Recherche par image · page Analytique à 5 onglets (ventes, produits, clients, géographie et paiements, opérations) · données de démonstration · migrations.

## Pas encore fait (hors périmètre de cette livraison)
* Page **Rapports** : l'ancienne version reste en place (rapport mensuel). À refaire : types de période, synthèse automatique, mise en page A4, historique.
* Lot 6 (autres pages : édition en ligne, kanban des commandes, helpdesk, paramètres en sections…) : seul le design system et l'export y sont appliqués.
* Lot 7 (notifications, e-mails, tâches planifiées, 2FA, remboursements, factures, prix de revient, variantes, sauvegarde…) : non commencé ;
  la journalisation couvre les exports (et les actions déjà journalisées par l'application).
* Analytique : marge (pas de prix de revient), carte du Maroc, treemap, conversion issue de la recherche image, export par graphique.

## Détail par tâche (fichiers touchés)

```
Refonte admin Vistora - taches 1 a 10 (cumulatif)

Copier chaque fichier a son emplacement dans vistora/ en remplacant l'ancien (meme arborescence).
SUPPRIMER l'ancien fichier static/js/admin.js (remplace par le dossier static/js/admin/ et static/js/admin-theme.js).

    pip install -r requirements.txt           (une seule fois ; Python 3.13 ; facultatif : pip install openpyxl pour les exports XLSX)
    python database/migrate.py
    python -m pytest -q                       -> tests existants + nouveaux (test_admin_*.py)
    python tools/seed_demo_analytics.py       -> donnees de demonstration (optionnel)
    python app.py                             -> /admin  (admin@vistora.ma / admin123)

Tache 5 (menu dynamique) :
  blueprints/admin_nav.py   definition unique du menu (groupes, icones, badges, roles)
  blueprints/admin_api.py   GET /admin/api/badges et GET /admin/api/search (cache 30 s, limitation de debit)
  blueprints/admin.py       import du module API (derniere ligne)
  core.py                   l'interrogation automatique des badges ne prolonge pas la session ; 401 JSON si expiree
  analytics.py              badge_counts() : compteurs du menu
  templates/admin/base.html menu groupes repliables, menu reduit, palette Ctrl+K, menu du compte, fil d'Ariane
  static/js/admin/*.js      modules ES : theme, sidebar, badges, palette, api, storage, main
  static/css/admin.css      styles du menu, de la palette et de la barre superieure
  tests/test_admin_menu.py  33 tests

Tache 6 (Chart.js local + courbe du CA) :
  static/vendor/chartjs/     Chart.js 4.4.7 allege (bundle ES, licences MIT, README de regeneration) - aucun CDN
  analytics.py               sales_trend() : courbe CA/commandes (jour/semaine/mois, comparaison prev/year), fonctions pures
  blueprints/admin_api.py    GET /admin/api/analytics/sales (validation stricte, limitation de debit) - schema : docs/ADMIN_API.md
  static/js/admin/charts.js  theme (jetons --viz-*), formats fr, suivi du theme ; trend.js : courbe interactive ; main.js : chargement a la demande
  templates/admin/analytics.html  panneau de la courbe (controles, tableau alternatif, etat erreur) ; ancien histogramme conserve sous <noscript>
  templates/admin/_icons.html     icone « table »
  static/css/admin.css       styles de la courbe
  tests/test_admin_trend.py  tests de la courbe (calculs, API, ressources)
  Hors zip : admin_extra.py n'a pas ete modifie (route analytics_page inchangee).

Tache 7 (tableau de bord) :
  analytics.py                dashboard_data() : 8 KPI (valeur, delta vs comparaison, sparkline), status_counts_period(), recent_orders(), relative_time()
  blueprints/admin_api.py     GET /admin/api/dashboard (+ dashboard_payload, utilise aussi par la page) - schema : docs/ADMIN_API.md
  blueprints/admin.py         route dashboard() : rendu serveur initial, ?range=&compare= valides sinon valeurs par defaut
  templates/admin/dashboard.html  REECRIT : barre de periode/comparaison, 8 cartes KPI, alertes cliquables, courbe du CA, donut des statuts, top produits, dernieres commandes
  static/js/admin/dashboard.js    actualisation sans rechargement (bouton + 60 s, pause onglet masque), erreur + « Reessayer », heure de mise a jour
  static/js/admin/trend.js        mode externe (data-trend-external) : la courbe suit la barre de periode du tableau de bord
  static/css/admin.css, main.js   styles et chargement a la demande
  tests/test_admin_dashboard.py   tests (calculs, API, page)
  A SAVOIR : dashboard.html est remplace en entier (il n'etait pas dans le zip) ; si un ancien test verifie un texte precis de l'ancienne page, ajustez-le.
  Hors perimetre pour l'instant : periode personnalisee, heatmap, entonnoir, sante du stock, bloc recherche image, activite recente (etapes suivantes).

Tache 8 (composant d'export) :
  exports.py                   jeux de donnees (ventes, produits, categories, villes, paiements), CSV en flux (BOM, separateur, anti-formules), XLSX facultatif
  blueprints/admin_api.py      GET /admin/api/export/<jeu> (journalise, limite de debit) + context processor xlsx_available
  templates/admin/_ui.html     macro export_menu (reutilisable partout)
  static/js/admin/export.js    menu accessible, telechargement avec etat de chargement ; ui.js : toasts
  templates/admin/*.html       analytics, dashboard, products, orders, audit, customers : les liens « CSV » sont remplaces par le composant
                               (analytics : exporter n'est plus dans les onglets de periode)
  tests/test_admin_export.py   tests (CSV, API, journal, pages, JS)
  Facultatif : pip install openpyxl  (active XLSX). Reglage « export_separator » lu s'il existe dans les reglages (ajout au formulaire : lot Parametres).
  A SAVOIR : les exports CSV existants (?export=csv des routes de admin_extra.py / admin.py) sont conserves et appeles par le menu, mais leur fonction
  csv_response (admin_extra.py, absent du zip) n'a pas ete modifiee : pour y appliquer BOM, separateur et anti-formules, faites-lui utiliser exports.csv_stream.
  Feedback (votes par produit) et Recherche par image : leur menu arrive avec l'etape 9.

Tache 9 (page Recherche par image) :
  analytics.py                 image_search_data() : 6 KPI (recherches, sans resultat, duree mediane, similarite du 1er resultat, satisfaction, precision@1) avec delta,
                               courbe, histogramme des scores + seuil actuel, durees (p50/p95), sources, categories, precision par position, produits mal notes / les plus affiches
  blueprints/admin.py          route /admin/image-search (rendu serveur, ?range=7|30|90|365&compare=none|prev|year)
  blueprints/admin_api.py      GET /admin/api/image-search (+ image_search_payload, limite de debit) - schema : docs/ADMIN_API.md
  blueprints/admin_nav.py      l'entree « Recherche par image » du menu pointe vers la nouvelle page (les anciennes restent actives : search_stats, feedback)
  exports.py                   jeux « image_searches » (par jour) et « image_votes » (par produit) pour le menu Exporter
  templates/admin/image_search.html, static/js/admin/imagesearch.js, static/js/admin/main.js, static/css/admin.css
  tests/test_admin_image_search.py   21 tests (calculs, API, page, exports, JS)
  A SAVOIR : l'ancienne page /admin/search-stats (admin_extra.py, absent du zip) n'est PAS modifiee : elle reste accessible par le bouton « Evaluer le moteur »
  (evaluation sur le catalogue). La nouvelle page ne la remplace pas ; les alertes du tableau de bord pointent maintenant vers la nouvelle page.
  Les tests de la tache 9 utilisent les fixtures db_path et admin du conftest du projet (absent du zip) ; ils ont ete executes ici avec un conftest de remplacement.
  Hors perimetre : le bloc « recherche image » du tableau de bord, la periode personnalisee, le menu d'export sur Votes par produit (page feedback).


Tache 10 (page Analytique a 5 onglets) - base : votre zip 1-9 :
  analytics_deep.py             calculs purs des 5 onglets (module separe : analytics.py n'est pas modifie)
  blueprints/admin_api.py       GET /admin/api/analytics/<section> etendu (sales-detail, products, clients, geo, ops) + filtre categorie (analytics_categories())
  templates/admin/analytics.html  REECRIT : filtres (periode, comparaison, regroupement, categorie), 5 onglets accessibles, panneaux avec « Voir en tableau » et plein ecran
  static/js/admin/analytics.js  rendu des onglets a la demande, zoom par glissement, annotations de pics/creux, heatmap, RFM, cohortes
  static/js/admin/charts.js     + makeTable(), baseOptions()
  static/css/admin.css, _icons.html (icone « expand »), main.js
  tests/test_admin_analytics.py tests (valeurs exactes sur un jeu connu, API, page)
  Verifie ici : calculs sur 1 802 commandes de demo (< 20 ms par section), 14 tests purs, JS execute sans erreur dans jsdom sur les vraies reponses.
  Non verifie ici : tests API/page (necessitent l'application), rendu visuel dans un vrai navigateur.
  Hors perimetre (documente) : marge (pas de prix de revient), carte du Maroc, treemap, conversion recherche image, export par graphique.
  L'ancienne route analytics_page et ses exports ?export=sales|products|categories sont conservees (admin_extra.py non modifie).

```
