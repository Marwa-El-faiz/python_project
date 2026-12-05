"""Phase 6 : le recadrage est fait dans le navigateur (JavaScript). Ces tests vérifient que le HTML et le script sont en place ;
le comportement (glisser les coins, image envoyée) a été vérifié à la main dans un vrai navigateur (voir README)."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_la_fenetre_d_apercu_contient_le_cadre_de_recadrage(client):
    html = client.get("/").get_data(as_text=True)
    assert 'id="crop-frame"' in html and html.count("data-handle=") == 4
    assert 'data-preview="resetcrop"' in html and 'id="preview-img"' in html


def test_le_script_gere_le_recadrage():
    js = open(os.path.join(ROOT, "static", "js", "app.js"), encoding="utf-8").read()
    for needle in ("croppedCanvas", "pointerdown", "toBlob", "recadree.jpg", "resetcrop"):
        assert needle in js
    assert "1600" in js                                   # l'image recadrée envoyée est limitée à 1600 px


def test_le_serveur_accepte_une_image_recadree(client):
    from conftest import image_file, search_with
    r = search_with(client, image_file((359, 427), "JPEG"), "recadree.jpg")
    assert "Similarité" in r.get_data(as_text=True)
