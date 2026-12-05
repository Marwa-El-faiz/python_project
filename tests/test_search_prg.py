"""B12 : recherche par image en Post/Redirect/Get ; la session ne garde que des ids et des scores."""
import io

from conftest import csrf, image_file


def post_image(client, q=""):
    return client.post("/search", data={"image": (image_file(), "photo.png"), "q": q, "csrf_token": csrf(client)},
                       content_type="multipart/form-data")


def test_le_post_redirige_vers_une_page_en_get(client):
    r = post_image(client)
    assert r.status_code == 303 and r.headers["Location"].endswith("/search?visual=1")


def test_la_page_de_resultats_se_recharge_sans_renvoi(client):
    post_image(client)
    premier = client.get("/search?visual=1").get_data(as_text=True)
    second = client.get("/search?visual=1").get_data(as_text=True)         # rechargement / retour arrière : un simple GET
    assert premier == second and "Similarité 95 %" in premier


def test_session_sans_photo_seulement_ids_et_scores(client):
    post_image(client)
    with client.session_transaction() as sess:
        assert sess["visual"] == {"q": "", "ranked": [[5, .95], [1, .8], [3, .6], [2, .55]]}


def test_texte_filtre_aussi_apres_redirection(client):
    post_image(client, q="lampe")
    html = client.get("/search?visual=1").get_data(as_text=True)
    assert "Lampe de bureau" in html and "Théière" not in html


def test_get_visual_sans_recherche_precedente(client):
    r = client.get("/search?visual=1", follow_redirects=True)
    assert "expiré" in r.get_data(as_text=True)


def test_image_invalide_ne_cree_pas_de_resultats(client):
    r = client.post("/search", data={"image": (io.BytesIO(b"pas une image"), "x.jpg"), "csrf_token": csrf(client)},
                    content_type="multipart/form-data")
    assert r.status_code == 302
    with client.session_transaction() as sess:
        assert "visual" not in sess
