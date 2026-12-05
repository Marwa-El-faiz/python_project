"""A5 : un seul avis par utilisateur et produit (upsert) + migration idempotente."""
import os
import sqlite3
import sys

import pytest
from conftest import ROOT, csrf, rows

sys.path.insert(0, os.path.join(ROOT, "database"))
import migrate  # noqa: E402


def poster(client, pid, note, texte="avis"):
    return client.post("/product/%d/review" % pid, data={"rating": note, "comment": texte, "csrf_token": csrf(client)},
                       follow_redirects=True)


def test_A5_un_seul_avis_par_utilisateur_et_produit(logged, db_path):
    for note in ("5", "1"):
        poster(logged, 2, note, "avis %s" % note)
    assert rows(db_path, "SELECT COUNT(*) FROM reviews WHERE user_id=1 AND product_id=2") == [(1,)]


def test_A5_le_second_envoi_met_a_jour_et_la_moyenne_suit(logged, db_path):
    assert "Merci pour votre avis" in poster(logged, 2, "5", "super").get_data(as_text=True)
    assert "mis à jour" in poster(logged, 2, "2", "finalement bof").get_data(as_text=True)
    assert rows(db_path, "SELECT rating, comment FROM reviews WHERE product_id=2") == [(2, "finalement bof")]
    page = logged.get("/product/2").get_data(as_text=True)
    assert "finalement bof" in page and "super" not in page


def test_A5_avis_sur_produits_differents_et_autres_utilisateurs_ok(logged, db_path):
    poster(logged, 2, "4")
    poster(logged, 3, "3")
    assert rows(db_path, "SELECT COUNT(*) FROM reviews") == [(2,)]


def test_A5_avis_sur_produit_inconnu_404(logged):
    assert logged.post("/product/999/review", data={"rating": 5, "comment": "x", "csrf_token": csrf(logged)}).status_code == 404


def test_A5_la_base_refuse_un_doublon_meme_en_sql(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO reviews (user_id, product_id, rating) VALUES (1, 2, 5)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO reviews (user_id, product_id, rating) VALUES (1, 2, 3)")
    conn.close()


@pytest.fixture
def ancienne_base(tmp_path):
    """Base d'avant A5 : schéma sans index unique, avec un doublon."""
    from database.init_db import SCHEMA, SCHEMA_V2
    path = str(tmp_path / "ancienne.db")
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_V2)
    conn.execute("DROP INDEX ux_reviews_user_product")
    conn.execute("INSERT INTO users (id, name, email, password_hash) VALUES (1,'A','a@a.ma','x')")
    conn.execute("INSERT INTO products (id, name, category, price, image_path) VALUES (1,'P','Maison',10,'dataset/x.jpg')")
    conn.executemany("INSERT INTO reviews (user_id, product_id, rating, comment) VALUES (1,1,?,?)", [(5, "ancien"), (2, "récent")])
    conn.commit()
    conn.close()
    return path


def test_A5_migration_refuse_de_supprimer_sans_accord(ancienne_base):
    with pytest.raises(SystemExit) as e:
        migrate.migrate(ancienne_base)
    assert "--keep-latest" in str(e.value)
    assert rows(ancienne_base, "SELECT COUNT(*) FROM reviews") == [(2,)]         # rien n'a été supprimé


def test_A5_migration_keep_latest_puis_idempotente(ancienne_base):
    assert migrate.migrate(ancienne_base, keep_latest=True)
    assert rows(ancienne_base, "SELECT rating, comment FROM reviews") == [(2, "récent")]
    assert os.path.exists(ancienne_base + ".bak")                                 # sauvegarde créée
    assert migrate.migrate(ancienne_base) == []                                   # 2e passage : rien à faire
    assert migrate.migrate(ancienne_base) == []


def test_A5_migration_sur_base_saine(ancienne_base):
    sqlite3.connect(ancienne_base).execute("DELETE FROM reviews").connection.commit()
    assert any(etape.startswith("A5") for etape in migrate.migrate(ancienne_base))   # A5 appliquée (les étapes plus récentes aussi)
