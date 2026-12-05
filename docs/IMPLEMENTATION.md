# Mise en œuvre du benchmark (25/11/2026)

## Fait (et testé : 277 tests, dont `tests/test_v2_features.py`)
| Écart du benchmark | Réalisation |
|---|---|
| F1 Produits visuellement similaires | Fiche produit : moteur CBIR, en stock, repli catégorie si panne |
| F2 Évaluation publiée | `docs/evaluation.md`, 130 requêtes hors catalogue, niveau sous-catégorie |
| F3 Vrai catalogue | 1 188 photos réelles (Mode) — **autres catégories encore factices**, voir SOURCES.md |
| F4 Retours / rétractation | Page `/retours`, demande de retour (7 jours après livraison), décision admin (stock remis), CGV à cocher |
| F5 Annulation | Tant que « Confirmée », stock restitué en transaction |
| F6 Mot de passe oublié, profil | Jeton à usage unique 30 min (empreinte stockée), lien dans les logs, profil nom + mot de passe |
| F7 Retour « pertinent » | Boutons sur les résultats, 1 vote/résultat/recherche, export CSV admin |
| F8 Ruptures exclues | Résultats visuels en stock seulement (désactivable) |
| F9 Paiement à la livraison, ville en liste | 2 modes de paiement simulés, 40 villes marocaines |
| F10 Avis « achat vérifié » + avis « utile » | Jointure sur les commandes non annulées |
| Mentions légales, confidentialité, contact | Pages + formulaire de contact + boîte de réception admin (valeurs de démonstration) |
| Meta, sitemap, robots, JSON-LD, cookies | Fait |
| Sous-catégories, filtre couleur, pages marque | Fait (couleur = heuristique) |
| Suggestions, correction « vouliez-vous dire », recherches récentes | `/suggest` + JS |
| Comparateur, alerte retour en stock, adresses enregistrées, reçu imprimable | Fait |
| Historique des recherches photo | Résultats seulement, jamais la photo |
| Admin : utilisateurs, journal d'activité, messages, retours de recherche | Fait |
| Moteur CBIR réel | **Moteur de référence** (`VISTORA_ENGINE=baseline`) ; le fichier de Meriem reste intact (`cbir_engine`) |

## Pas fait
- **Import CSV de produits en masse** (admin) : remplacé par `tools/import_dataset.py` en ligne de commande.
- **Sélection d'objet** multiple dans la photo, **achat sans compte**, **questions-réponses produit**.
- **Photos réelles pour Maison, Beauté, Artisanat, Électronique, Jouets** (aucune source accessible depuis l'environnement).
- Hors périmètre assumé : arabe/RTL, variantes et multi-photos, paiement réel, application mobile, marketplace.
- Le délai de rétractation de 7 jours et le contenu des pages légales sont **à vérifier sur le texte officiel** (loi 31-08, 09-08).
- Pas d'audit visuel / accessibilité des nouvelles pages (mise en page ajoutée dans `static/css/app.css`, vue seulement par les tests).
- Le formulaire admin d'édition de produit n'expose pas encore la **sous-catégorie** ni la **couleur** (renseignées à l'import ; la couleur
  n'est pas recalculée quand un produit est créé ou modifié dans l'admin).

## v3 — Espace professionnel (administration)

**Séparation** : un compte administrateur est redirigé vers `/admin` après connexion et n'a plus accès au panier, aux commandes, aux
favoris, aux avis ni au compte client (garde `admin_guard` dans `core.py`). La boutique reste consultable en **lecture seule**
(bandeau « Aperçu »). Déconnexion automatique après inactivité (réglage, 30 min par défaut).

**Rôles** : *super-administrateur* (tout) et *gestionnaire* (tableau de bord, analytique, rapports, produits, commandes, stock, clients en
lecture, avis, messages ; **pas** de réglages, codes promo, équipe, journal, moteur CBIR). Comptes désactivables (clients et équipe).

**Pages** : Tableau de bord (KPI, alertes, graphique 30 j) · Analytique (période, catégories, sous-catégories, top produits, villes,
paiements, annulations/retours + motifs, exports CSV) · Recherche par image (recherches, 👍/👎, produits mal notés, Precision@K sur votes,
évaluation depuis l'interface) · Rapports (mensuel imprimable, bon de livraison, facture) · Produits (filtres, archivage, actions groupées
prix/stock, export CSV) · Commandes (filtres, annulation admin avec remise en stock, note interne, historique des statuts, impression) ·
Stock (mouvements, réapprovisionnement) · Clients (fiche, désactivation, CSV) · Avis (modération) · Messages (réponse) · Codes promo
(expiration, minimum, limite d'usage) · Paramètres (livraison, seuil gratuit, délai de retour, seuil de recherche, stock bas, inactivité) ·
Moteur CBIR (état, réindexation) · Équipe · Journal (filtres administrateur/date/mot clé, CSV).

**Base** : migration `v3` idempotente (`python database/migrate.py`) : colonnes `users.admin_role/is_active/last_login`, `products.active`,
`orders.admin_note/cancel_reason`, `promo_codes.expires_at/min_amount/max_uses`, `contact_messages.reply` ; tables `settings`,
`order_history`, `stock_movements`.

**Non fait (honnêtement)** : import CSV/zip de produits en masse, détail de la fiche produit pour sous-catégorie/couleur dans le formulaire
admin, envoi réel d'e-mails (la réponse est enregistrée + lien « Répondre par e-mail »), double authentification admin.
Comptes de démo : `admin@vistora.ma / admin123` (super), `gestionnaire@vistora.ma / gestion123` (gestionnaire).
