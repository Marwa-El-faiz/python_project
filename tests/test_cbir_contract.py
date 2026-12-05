"""Contrat d'intégration : search_similar(image_path, top_k) -> [(product_id, score), ...]
Ces tests s'appliqueront aussi au vrai moteur de Meriem : seul le bouchon est remplacé."""
import importlib

import pytest
from conftest import image_file


@pytest.fixture
def moteur(db_path, tmp_path, monkeypatch):
    module = importlib.import_module("cbir.cbir_engine")
    monkeypatch.setattr(module, "DB_PATH", db_path)
    image = tmp_path / "requete.jpg"
    image.write_bytes(image_file().getvalue())
    return module.search_similar, str(image)


def test_format_de_sortie(moteur):
    search, path = moteur
    res = search(path, top_k=3)
    assert 0 < len(res) <= 3
    assert all(isinstance(pid, int) and isinstance(score, float) for pid, score in res)
    assert all(0.0 <= score <= 1.0 for _, score in res)


def test_tri_decroissant(moteur):
    search, path = moteur
    scores = [s for _, s in search(path, top_k=5)]
    assert scores == sorted(scores, reverse=True)


def test_identifiants_existent_en_base(moteur, db_path):
    from conftest import rows
    search, path = moteur
    ids = {r[0] for r in rows(db_path, "SELECT id FROM products")}
    assert {pid for pid, _ in search(path, top_k=5)} <= ids


def test_resultat_deterministe(moteur):
    search, path = moteur
    assert search(path, top_k=5) == search(path, top_k=5)


# ----- contrat étendu (proposition) : index_product / remove_product, vecteurs rangés par product_id
@pytest.fixture
def module(db_path, tmp_path, monkeypatch):
    mod = importlib.import_module("cbir.cbir_engine")
    monkeypatch.setattr(mod, "DB_PATH", db_path)
    monkeypatch.setattr(mod, "_VECTORS", {})
    monkeypatch.setattr(mod, "_REMOVED", set())
    image = tmp_path / "produit.jpg"
    image.write_bytes(image_file().getvalue())
    mod.requete = str(image)
    return mod


def test_index_product_associe_le_vecteur_au_product_id(module):
    module.index_product(3, module.requete)
    module.index_product(5, module.requete)
    assert set(module._VECTORS) == {3, 5}                      # clés = product_id, pas des positions


def test_remove_product_exclut_le_produit_sans_decaler_les_autres(module):
    avant = {pid for pid, _ in module.search_similar(module.requete, top_k=10)}
    module.index_product(3, module.requete)
    assert module.remove_product(3) is True and module.remove_product(3) is False
    apres = {pid for pid, _ in module.search_similar(module.requete, top_k=10)}
    assert apres == avant - {3} and 3 not in module._VECTORS


def test_reindexer_un_produit_retire_le_remet_dans_les_resultats(module):
    module.remove_product(3)
    module.index_product(3, module.requete)
    assert 3 in {pid for pid, _ in module.search_similar(module.requete, top_k=10)}


def test_index_product_refuse_les_entrees_invalides(module):
    with pytest.raises(FileNotFoundError):
        module.index_product(1, "/introuvable.jpg")
    with pytest.raises(TypeError):
        module.index_product("1", module.requete)


def test_le_bouchon_se_declare_comme_tel():
    assert importlib.import_module("cbir.cbir_engine").IS_STUB is True
