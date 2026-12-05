"""A7 : seuil de similarité configurable, absolu ou relatif ; libellé « Similarité N % »."""
import pytest

import config
from app import create_app
from conftest import csrf, image_file
from ranking import filter_ranked

RANKED = [(5, .95), (1, .80), (3, .60), (2, .55), (4, .40)]


def test_seuil_absolu():
    assert [p for p, _ in filter_ranked(RANKED, "absolute", .60)] == [5, 1, 3]


def test_seuil_relatif_suit_le_meilleur_score():
    assert [p for p, _ in filter_ranked(RANKED, "relative", ratio=.8)] == [5, 1]            # >= 0,76
    bas = [(7, .40), (8, .35), (9, .20)]                                                    # modèle aux scores bas : l'absolu viderait tout
    assert filter_ranked(bas, "absolute", .50) == []
    assert [p for p, _ in filter_ranked(bas, "relative", ratio=.8)] == [7, 8]               # >= 0,32


def test_liste_vide():
    assert filter_ranked([], "relative") == [] and filter_ranked([], "absolute") == []


def test_reglages_depuis_l_environnement():
    cfg, problems = config.threshold_settings({"VISTORA_THRESHOLD_MODE": "Relative", "VISTORA_MIN_SCORE": "0,65"})
    assert cfg == {"THRESHOLD_MODE": "relative", "MIN_SCORE": .65, "RELATIVE_RATIO": .80} and not problems


def test_valeurs_invalides_ignorees_et_signalees():
    cfg, problems = config.threshold_settings({"VISTORA_THRESHOLD_MODE": "zzz", "VISTORA_MIN_SCORE": "2", "VISTORA_RELATIVE_RATIO": "abc"})
    assert cfg == {"THRESHOLD_MODE": "absolute", "MIN_SCORE": .50, "RELATIVE_RATIO": .80} and len(problems) == 3


def recherche(client):
    r = client.post("/search", data={"image": (image_file(), "p.png"), "csrf_token": csrf(client)},
                    content_type="multipart/form-data", follow_redirects=True)
    return r.get_data(as_text=True)


def test_mode_relatif_dans_l_application(db_path, uploads, monkeypatch):
    from blueprints import search as search_bp
    monkeypatch.setattr(search_bp, "search_similar", lambda path, top_k=10: RANKED[:top_k])
    app = create_app({"DB_PATH": db_path, "UPLOAD_DIR": str(uploads), "TESTING": True, "THRESHOLD_MODE": "relative", "RELATIVE_RATIO": .8})
    html = recherche(app.test_client())
    assert "Robe d&#39;été" in html and "Babouches" in html and "Lampe de bureau" not in html


def test_mode_absolu_par_defaut_inchange(client):
    html = recherche(client)
    assert "Lampe de bureau" in html and "Vase en céramique" not in html                     # 0,60 gardé, 0,40 écarté


def test_libelle_similarite_et_infobulle(client):
    html = recherche(client)
    assert "Similarité 95 %" in html and "% similaire" not in html
    assert "pas une probabilité" in html and "title=" in html
