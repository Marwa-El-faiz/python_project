"""Définition UNIQUE du menu de l'administration : sert au menu latéral (base.html) et aux « pages » de la recherche globale.

Chaque entrée : libellé, endpoint, endpoints qui la rendent active, icône (templates/admin/_icons.html), clé de badge,
ton du badge, réservée au super-administrateur ou non, mots-clés de recherche. Aucune dépendance à Flask (testable) :
`url_for` est passé en paramètre.
"""
import unicodedata


def _item(label, endpoint, prefixes, icon, badge=None, tone="warn", super_only=False, params=None, when=None, unless=None, keywords=""):
    return dict(label=label, endpoint=endpoint, prefixes=tuple(prefixes), icon=icon, badge=badge, tone=tone, super_only=super_only,
                params=params or {}, when=when, unless=unless, keywords=keywords)


NAV = (
    ("pilotage", "Pilotage", (
        _item("Tableau de bord", "admin.dashboard", ["admin.dashboard"], "dashboard", keywords="accueil synthese"),
        _item("Analytique", "admin.analytics_page", ["admin.analytics_page"], "analytics", keywords="statistiques ventes chiffre affaires"),
        _item("Recherche par image", "admin.image_search", ["admin.image_search", "admin.search_stats", "admin.feedback"], "image-search", "bad", "warn",
              keywords="cbir precision votes evaluation seuil score photo"),
        _item("Rapports", "admin.reports", ["admin.reports"], "report", keywords="pdf mensuel imprimer"),
    )),
    ("catalogue", "Catalogue & ventes", (
        _item("Produits", "admin.products", ["admin.products", "admin.product_new", "admin.product_edit", "admin.products_import"], "box",
              keywords="articles catalogue import"),
        _item("Commandes", "admin.orders", ["admin.orders", "admin.order_detail"], "orders", "orders", "warn",
              unless={"status": "Retour demandé"}, keywords="livraison expedition"),
        _item("Retours", "admin.orders", ["admin.orders", "admin.order_detail"], "return", "returns", "danger",
              params={"status": "Retour demandé"}, when={"status": "Retour demandé"}, keywords="remboursement demandes"),
        _item("Stock", "admin.stock", ["admin.stock"], "stock", "stock", "danger", keywords="rupture reassort inventaire"),
        _item("Codes promo", "admin.promos", ["admin.promos"], "tag", super_only=True, keywords="reduction coupon"),
    )),
    ("clients", "Clients & contenu", (
        _item("Clients", "admin.customers", ["admin.customers", "admin.customer"], "users", keywords="comptes acheteurs"),
        _item("Avis", "admin.reviews", ["admin.reviews"], "star", keywords="notes commentaires moderation"),
        _item("Messages", "admin.messages", ["admin.messages"], "message", "messages", "warn", keywords="contact support"),
    )),
    ("systeme", "Système", (
        _item("Paramètres", "admin.settings_page", ["admin.settings_page"], "settings", super_only=True, keywords="reglages seuil session"),
        _item("Moteur de recherche image", "admin.cbir", ["admin.cbir"], "cpu", super_only=True, keywords="cbir index reindexer"),
        _item("Équipe", "admin.users", ["admin.users"], "shield", super_only=True, keywords="utilisateurs roles gestionnaires"),
        _item("Journal d’activité", "admin.audit_page", ["admin.audit_page"], "journal", super_only=True, keywords="audit historique actions"),
    )),
)


def fold(text):
    """Minuscules sans accents : « Équipe » et « equipe » se correspondent."""
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))


def _active(item, endpoint, args):
    if endpoint not in item["prefixes"]:
        return False
    if item["when"] and any(args.get(k) != v for k, v in item["when"].items()):
        return False
    if item["unless"] and all(args.get(k) == v for k, v in item["unless"].items()):
        return False
    return True


def visible_items(role):
    """[(clé de groupe, libellé de groupe, entrée)] accessibles à ce rôle (le gestionnaire ne voit pas les entrées « super »)."""
    return [(gk, gl, it) for gk, gl, items in NAV for it in items if role == "super" or not it["super_only"]]


def build_nav(role, endpoint, args, badges, url_for):
    """(groupes à afficher, (groupe, page) courant ou None). Les groupes vides pour ce rôle disparaissent."""
    groups, current = [], None
    for gk, gl, items in NAV:
        shown = []
        for it in items:
            if it["super_only"] and role != "super":
                continue
            active = _active(it, endpoint, args)
            row = dict(it, url=url_for(it["endpoint"], **it["params"]), active=active, count=badges.get(it["badge"], 0) if it["badge"] else 0)
            if active and current is None:
                current = (gl, it["label"])
            shown.append(row)
        if shown:
            groups.append(dict(key=gk, label=gl, entries=shown, active=any(r["active"] for r in shown)))
    return groups, current


def search_pages(role, q):
    """Entrées de menu accessibles dont le libellé ou les mots-clés contiennent `q` (tout si `q` est vide)."""
    needle = fold(q)
    return [(gl, it) for _, gl, it in visible_items(role) if not needle or needle in fold(it["label"]) or needle in fold(it["keywords"])]
