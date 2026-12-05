"""Fixtures communes : base SQLite temporaire, client Flask, utilitaires (CSRF, connexion, images)."""
import io
import os
import re
import sqlite3
import sys
import tempfile

import pytest
from PIL import Image
from werkzeug.security import generate_password_hash

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
LOG_DIR = tempfile.mkdtemp(prefix="vistora-logs-")      # les tests n'écrivent jamais dans logs/ du projet
os.environ["VISTORA_LOG_DIR"] = LOG_DIR
os.environ["VISTORA_ENGINE"] = "cbir_engine"     # les tests utilisent le bouchon (contrat) ; le moteur de référence a ses propres tests

from app import create_app                 # noqa: E402
from blueprints import auth as auth_bp, search as search_bp   # noqa: E402
from database.init_db import SCHEMA, SCHEMA_V2   # noqa: E402

PRODUCTS = [  # id, nom, catégorie, prix, ancien prix, stock
    (1, "Babouches en cuir", "Artisanat", 189, 249, 3),
    (2, "Théière en laiton", "Artisanat", 240, None, 14),
    (3, "Lampe de bureau", "Maison", 180, None, 20),
    (4, "Vase en céramique", "Maison", 120, None, 0),       # en rupture de stock
    (5, "Robe d'été", "Mode", 250, 320, 12),
]


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executescript(SCHEMA_V2)
    for pid, name, cat, price, old, stock in PRODUCTS:
        conn.execute("INSERT INTO products (id, name, category, price, old_price, image_path, brand, description, stock)"
                     " VALUES (?,?,?,?,?,?,?,?,?)",
                     (pid, name, cat, price, old, "dataset/test/%d.jpg" % pid, "Marque test", "Description test", stock))
    conn.execute("INSERT INTO users (id, name, email, password_hash) VALUES (1,'Yasmine El Mansouri','yasmine@email.ma',?)",
                 (generate_password_hash("vistora123"),))
    conn.execute("INSERT INTO users (id, name, email, password_hash, is_admin) VALUES (99,'Administrateur','admin@vistora.ma',?,1)",
                 (generate_password_hash("admin123"),))
    conn.execute("INSERT INTO promo_codes (code, percent) VALUES ('BIENVENUE10', 10)")
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def uploads(tmp_path):
    folder = tmp_path / "uploads"
    folder.mkdir()
    return folder


@pytest.fixture(autouse=True)
def reset_login_failures():
    auth_bp.LOGIN_FAILURES.clear()          # chaque test repart sans échecs de connexion mémorisés
    yield
    auth_bp.LOGIN_FAILURES.clear()


@pytest.fixture
def dataset(tmp_path):
    folder = tmp_path / "dataset"
    folder.mkdir()
    return folder


@pytest.fixture
def client(db_path, uploads, dataset, monkeypatch):
    # moteur CBIR remplacé par un faux déterministe (le contrat est testé à part)
    monkeypatch.setattr(search_bp, "search_similar",
                        lambda path, top_k=10: [(5, .95), (1, .80), (3, .60), (2, .55), (4, .40)][:top_k])
    app = create_app({"DB_PATH": db_path, "UPLOAD_DIR": str(uploads), "DATASET_DIR": str(dataset),
                      "TESTING": True})
    return app.test_client()


def csrf(client, path="/"):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)


def login(client, email="yasmine@email.ma", password="vistora123"):
    return client.post("/login", data={"email": email, "password": password, "csrf_token": csrf(client, "/login")})


@pytest.fixture
def logged(client):
    assert login(client).status_code == 302
    return client


@pytest.fixture
def admin(client):
    assert login(client, "admin@vistora.ma", "admin123").status_code == 302
    return client


def ajax(client):
    return {"X-CSRF-Token": csrf(client), "X-Requested-With": "fetch"}


def image_file(size=(300, 300), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(buf, fmt)
    buf.seek(0)
    return buf


def search_with(client, fileobj, name):
    return client.post("/search", data={"image": (fileobj, name), "csrf_token": csrf(client)},
                       content_type="multipart/form-data", follow_redirects=True)


def rows(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()
