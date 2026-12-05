"""Design system de l'administration : aucun pictogramme texte, icônes SVG, thème sombre, pas de gestionnaire en ligne."""
import glob
import re
from pathlib import Path

import pytest
from conftest import ajax  # noqa: F401  (garantit que conftest est importé avec ses fixtures)

ROOT = Path(__file__).resolve().parent.parent
# emojis et caractères-icônes : pictogrammes, symboles divers, dingbats (✓ ✕ ★), flèches, formes géométriques (▲ ▼), ⬇, ☰, sélecteurs d'emoji
PICTO = re.compile("[\u2190-\u21ff\u2300-\u23ff\u25a0-\u25ff\u2600-\u27bf\u2900-\u297f\u2b00-\u2bff\ufe0e\ufe0f\u200d\U0001f000-\U0001faff]")


def fichiers_admin():
    patterns = ["templates/admin/**/*.html", "static/js/admin*.js", "static/js/admin/**/*.js", "static/css/admin.css"]
    return sorted({p for pat in patterns for p in glob.glob(str(ROOT / pat), recursive=True)})


def test_aucun_emoji_ni_caractere_icone_dans_l_admin():
    trouves = []
    for f in fichiers_admin():
        for n, ligne in enumerate(Path(f).read_text(encoding="utf-8").splitlines(), 1):
            for m in PICTO.finditer(ligne):
                trouves.append("%s:%d %r" % (Path(f).relative_to(ROOT), n, m.group()))
    assert not trouves, "pictogrammes interdits : " + ", ".join(trouves[:10])


def test_jeu_d_icones_complet():
    texte = (ROOT / "templates/admin/_icons.html").read_text(encoding="utf-8")
    for nom in ("download", "chevron-down", "menu", "sun", "moon", "thumbs-up", "thumbs-down", "arrow-left", "arrow-right", "close", "check"):
        assert "'%s':" % nom in texte, nom
    assert 'stroke-width="1.75"' in texte and 'stroke="currentColor"' in texte


def test_pas_de_gestionnaire_en_ligne_dans_le_menu_ni_la_barre():
    base = (ROOT / "templates/admin/base.html").read_text(encoding="utf-8")
    assert "onclick" not in base and "onsubmit" not in base         # compatible CSP stricte


def test_pages_admin_embarquent_icones_et_theme(admin):
    for url in ("/admin/", "/admin/analytics", "/admin/search-stats", "/admin/orders"):
        html = admin.get(url).get_data(as_text=True)
        assert 'js/admin-theme.js' in html and "data-theme-toggle" in html, url
        assert html.count("<svg") >= 10, url                          # une icône par entrée du menu au minimum
        assert 'aria-current="page"' in html, url


def test_theme_sombre_et_jetons_dans_la_feuille_de_style():
    css = (ROOT / "static/css/admin.css").read_text(encoding="utf-8")
    assert 'html[data-theme="dark"]' in css and "--viz-1" in css and "prefers-reduced-motion" in css
    for couleur in ("#3a6ea5", "#2a9d8f", "#e76f51", "#6d597a", "#1b7f3b", "#b42318"):
        assert couleur in css


def test_script_de_theme_respecte_la_preference_systeme():
    js = (ROOT / "static/js/admin-theme.js").read_text(encoding="utf-8")
    assert "prefers-color-scheme" in js and "localStorage" in js and "try" in js
