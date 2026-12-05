"""Migration v4 : colonnes de mesure de la recherche par image (idempotente, rétro-compatible)."""
import sqlite3

from database.migrate import columns, has_index, step_v4_cbir_columns


def ancienne_base():
    """Base en mémoire avec les deux tables dans leur état d'avant la v4."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE visual_searches (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            q TEXT NOT NULL DEFAULT '', ranked TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE search_feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, voter TEXT NOT NULL,
            product_id INTEGER NOT NULL, vote INTEGER NOT NULL, query_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO visual_searches (user_id, q, ranked) VALUES (1, 'x', '[[5, 0.9]]');
        INSERT INTO search_feedback (voter, product_id, vote, query_hash) VALUES ('u1', 5, 1, 'h');
    """)
    return conn


def test_ajoute_les_colonnes_et_est_idempotente():
    conn = ancienne_base()
    assert step_v4_cbir_columns(conn) is True
    assert {"duration_ms", "top_score", "result_count", "top_category", "engine",
            "threshold_mode", "source"} <= columns(conn, "visual_searches")
    assert {"rank", "score"} <= columns(conn, "search_feedback")
    assert has_index(conn, "idx_visual_created")
    assert step_v4_cbir_columns(conn) is False          # 2e passage : rien à faire


def test_anciennes_lignes_restent_lisibles_avec_null():
    conn = ancienne_base()
    step_v4_cbir_columns(conn)
    assert conn.execute("SELECT duration_ms, top_score, engine FROM visual_searches").fetchone() == (None, None, None)
    assert conn.execute("SELECT rank, score FROM search_feedback").fetchone() == (None, None)


def test_base_minimale_sans_tables():
    assert step_v4_cbir_columns(sqlite3.connect(":memory:")) is False


def test_user_id_devient_facultatif_sans_perdre_de_lignes():
    from database.migrate import step_v4_visual_user_nullable
    conn = ancienne_base()
    assert step_v4_visual_user_nullable(conn) is False          # colonnes v4 absentes : on attend l'étape précédente
    step_v4_cbir_columns(conn)
    assert step_v4_visual_user_nullable(conn) is True
    conn.execute("INSERT INTO visual_searches (user_id, ranked) VALUES (NULL, '[]')")   # un anonyme est désormais accepté
    assert conn.execute("SELECT COUNT(*), MIN(q) FROM visual_searches").fetchone() == (2, "")
    assert conn.execute("SELECT user_id, q, ranked FROM visual_searches WHERE id = 1").fetchone() == (1, "x", "[[5, 0.9]]")
    assert has_index(conn, "idx_visual_user") and has_index(conn, "idx_visual_created")
    assert step_v4_visual_user_nullable(conn) is False          # idempotente
