"""v4 : la recherche par image enregistre durée, score, moteur, catégorie… et le rang/score des votes."""
from conftest import ajax, image_file, rows, search_with

COLS = "user_id, q, result_count, top_score, source, threshold_mode"


def test_recherche_connectee_enregistre_les_mesures(logged, db_path):
    search_with(logged, image_file(), "x.png")
    uid, q, n, top, source, mode = rows(db_path, "SELECT %s FROM visual_searches" % COLS)[0]
    assert uid is not None and n >= 1 and top == 0.95 and source == "upload" and mode in ("absolute", "relative")
    duration, category = rows(db_path, "SELECT duration_ms, top_category FROM visual_searches")[0]
    assert duration >= 0 and category            # catégorie du 1er résultat renseignée


def test_visiteur_anonyme_enregistre_sans_donnee_personnelle(client, db_path):
    search_with(client, image_file(), "x.png")
    assert rows(db_path, "SELECT user_id, q, result_count > 0 FROM visual_searches") == [(None, "", 1)]


def test_source_inconnue_ramenee_a_upload(client, db_path):
    client.post("/search", data={"image": (image_file(), "x.png"), "source": "<script>", "csrf_token": __import__("conftest").csrf(client)},
                content_type="multipart/form-data")
    assert rows(db_path, "SELECT source FROM visual_searches") == [("upload",)]


def test_apercu_administrateur_ne_laisse_aucune_trace(admin, db_path):
    search_with(admin, image_file(), "x.png")
    assert rows(db_path, "SELECT COUNT(*) FROM visual_searches") == [(0,)]


def test_vote_memorise_rang_et_score(client, db_path):
    search_with(client, image_file(), "x.png")
    client.post("/search/feedback", data={"product_id": 1, "vote": 1}, headers=ajax(client))     # 2e du faux moteur : (1, .80)
    assert rows(db_path, "SELECT product_id, rank, score FROM search_feedback") == [(1, 2, 0.8)]


def test_anciennes_recherches_anonymisees_pas_supprimees(logged, db_path, monkeypatch):
    monkeypatch.setattr("blueprints.search.HISTORY_KEEP", 2)
    for _ in range(4):
        search_with(logged, image_file(), "x.png")
    assert rows(db_path, "SELECT COUNT(*) FROM visual_searches") == [(4,)]                      # toutes conservées pour les statistiques
    assert rows(db_path, "SELECT COUNT(*) FROM visual_searches WHERE user_id IS NOT NULL") == [(2,)]
    assert rows(db_path, "SELECT COUNT(*) FROM visual_searches WHERE user_id IS NULL AND q = ''") == [(2,)]
