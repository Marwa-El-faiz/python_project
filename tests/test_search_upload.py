"""Recherche par image : cas valides et validation côté serveur."""
import io

from conftest import image_file, search_with


def test_upload_valide_png(client, uploads):
    html = search_with(client, image_file(), "photo.png").get_data(as_text=True)
    assert "Classés selon leur ressemblance" in html and "Similarité 95 %" in html
    assert "data:image" not in html                                  # B12 : aucune photo n'est renvoyée par le serveur
    assert list(uploads.iterdir()) == []                             # la photo n'est jamais conservée


def test_upload_valide_webp(client):
    assert "Similarité" in search_with(client, image_file(fmt="WEBP"), "photo.webp").get_data(as_text=True)


def test_resultats_tries_et_seuil(client):
    html = search_with(client, image_file(), "photo.png").get_data(as_text=True)
    assert html.index("Robe d&#39;été") < html.index("Babouches")      # 0,95 avant 0,80
    assert "Vase en céramique" not in html                            # 0,40 < MIN_SCORE (0,50)


def test_texte_et_image_combines(client):
    html = search_with(client, image_file(), "photo.png").get_data(as_text=True)
    assert "Théière" in html
    r = client.post("/search", data={"image": (image_file(), "p.png"), "q": "lampe", "csrf_token": __import__("conftest").csrf(client)},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Lampe de bureau" in r.get_data(as_text=True) and "Théière" not in r.get_data(as_text=True)


def test_extension_refusee(client):
    html = search_with(client, io.BytesIO(b"%PDF-1.4 faux"), "document.pdf").get_data(as_text=True)
    assert "Format non pris en charge" in html


def test_faux_jpg(client):
    assert "image lisible" in search_with(client, io.BytesIO(b"ceci n'est pas une image"), "x.jpg").get_data(as_text=True)


def test_fichier_vide(client):
    assert "vide" in search_with(client, io.BytesIO(b""), "vide.jpg").get_data(as_text=True)


def test_image_trop_lourde(client):
    gros = io.BytesIO(b"\xff\xd8\xff" + b"0" * (5 * 1024 * 1024 + 10))
    assert "trop lourde" in search_with(client, gros, "gros.jpg").get_data(as_text=True)


def test_moteur_cbir_en_panne(client, monkeypatch):
    from blueprints import search as search_bp

    def boom(path, top_k=10):
        raise RuntimeError("modèle introuvable")

    monkeypatch.setattr(search_bp, "search_similar", boom)
    assert "momentanément indisponible" in search_with(client, image_file(), "photo.png").get_data(as_text=True)


def test_catalogue_vide(client, db_path):
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM products")
    conn.commit()
    conn.close()
    assert "catalogue est vide" in client.get("/search?q=x", follow_redirects=True).get_data(as_text=True)


# ------------------------------------------------------------------ A2 : images « bombes »
def test_A2_image_bombe_refusee_avant_decodage(client, monkeypatch):
    """8000×8000 px (64 Mpx) : refusée avec un message clair, sans jamais décoder les pixels."""
    from PIL import ImageFile
    decoded = []
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: decoded.append(1))
    html = search_with(client, image_file(size=(8000, 8000)), "bombe.png").get_data(as_text=True)
    assert "Image trop grande" in html and "Classés selon leur ressemblance" not in html
    assert not decoded


def test_A2_limite_exacte_25_megapixels(client):
    ok = search_with(client, image_file(size=(5000, 5000)), "limite.png").get_data(as_text=True)     # 25 000 000 px
    refuse = search_with(client, image_file(size=(5001, 5000)), "trop.png").get_data(as_text=True)   # 25 005 000 px
    assert "Classés selon leur ressemblance" in ok
    assert "Image trop grande" in refuse
