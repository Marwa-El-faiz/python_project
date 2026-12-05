"""Pages publiques : accueil, fiche produit, catégories, recherche texte."""


def test_accueil(client):
    r = client.get("/")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Vistora" in html and "Montre-nous" in html
    assert "Babouches en cuir" in html                      # produits suggérés issus de la base


def test_fiche_produit(client):
    r = client.get("/product/1")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Babouches en cuir" in html and "Plus que 3 en stock" in html


def test_produit_inconnu_404(client):
    assert client.get("/product/999").status_code == 404


def test_categorie(client):
    html = client.get("/category/Maison").get_data(as_text=True)
    assert "Lampe de bureau" in html and "Babouches" not in html


def test_categorie_inconnue_404(client):
    assert client.get("/category/Inexistante").status_code == 404


def test_recherche_texte(client):
    html = client.get("/search?q=lampe").get_data(as_text=True)
    assert "Lampe de bureau" in html and "Théière" not in html


def test_recherche_texte_sans_resultat(client):
    assert "Aucun résultat" in client.get("/search?q=zzzzzz").get_data(as_text=True)


def test_recherche_vide_redirige(client):
    r = client.get("/search")
    assert r.status_code == 302
    assert "Saisissez un mot" in client.get("/").get_data(as_text=True)
