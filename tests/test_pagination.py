"""A14 : 24 produits par page pour les catégories et la recherche texte."""
import sqlite3

import pytest


@pytest.fixture
def big_catalog(db_path):
    conn = sqlite3.connect(db_path)
    for i in range(60):                                              # 60 produits « Maison » de plus (5 existent déjà dont 2 Maison)
        conn.execute("INSERT INTO products (name, category, price, image_path, brand, stock) VALUES (?,?,?,?,?,?)",
                     ("Article numéro %02d" % i, "Maison", 10 + i, "dataset/test/x.jpg", "Marque", 5))
    conn.commit()
    conn.close()


def count_cards(html):
    return html.count('class="product-card"')


def test_categorie_24_par_page(client, big_catalog):
    html = client.get("/category/Maison").get_data(as_text=True)         # 62 produits → 3 pages
    assert count_cards(html) == 24 and "62 produits" in html and 'aria-current="page"' in html
    assert count_cards(client.get("/category/Maison?page=3").get_data(as_text=True)) == 14


def test_pages_ne_se_chevauchent_pas(client, big_catalog):
    import re
    ids = [set(re.findall(r'data-id="(\d+)"', client.get("/category/Maison?page=%d" % n).get_data(as_text=True)))
           for n in (1, 2, 3)]
    assert not (ids[0] & ids[1]) and not (ids[1] & ids[2]) and len(ids[0] | ids[1] | ids[2]) == 62


def test_recherche_texte_paginee_et_garde_le_mot(client, big_catalog):
    html = client.get("/search?q=Article").get_data(as_text=True)
    assert count_cards(html) == 24 and "60 produits trouvés" in html
    assert "q=Article" in html and "page=2" in html                    # les liens de page gardent la recherche


def test_numero_de_page_invalide_ramene_a_une_page_valide(client, big_catalog):
    assert count_cards(client.get("/category/Maison?page=999").get_data(as_text=True)) == 14
    assert count_cards(client.get("/category/Maison?page=-4").get_data(as_text=True)) == 24
    assert client.get("/category/Maison?page=abc").status_code == 200


def test_pas_de_pagination_quand_une_seule_page(client):
    assert 'class="pagination"' not in client.get("/category/Mode").get_data(as_text=True)
