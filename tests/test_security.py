"""CSRF et redirections."""
import pytest
from conftest import csrf


def test_post_sans_jeton_csrf_refuse(client):
    assert client.post("/login", data={"email": "yasmine@email.ma", "password": "vistora123"}).status_code == 400


def test_post_jeton_csrf_invalide_refuse(client):
    client.get("/")
    assert client.post("/login", data={"email": "a", "password": "b", "csrf_token": "faux"}).status_code == 400


@pytest.mark.parametrize("cible, attendu", [("/ok", "/ok"), ("//evil.com", "/"), ("https://evil.com", "/")])
def test_redirection_next_sure(client, cible, attendu):
    r = client.post("/login?next=" + cible, data={"email": "yasmine@email.ma", "password": "vistora123",
                                                  "csrf_token": csrf(client, "/login")})
    assert r.headers["Location"] == attendu


def test_next_antislash_reste_interne(client):
    r = client.post("/login?next=/\\evil.com", data={"email": "yasmine@email.ma", "password": "vistora123",
                                                     "csrf_token": csrf(client, "/login")})
    loc = r.headers["Location"]
    assert loc.startswith("/") and not loc.startswith("//") and "://" not in loc


def test_jinja_echappe_les_entrees(client):
    html = client.get("/search?q=%3Cscript%3Ealert(1)%3C/script%3E").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html


# ------------------------------------------------------------------ A4 : configuration
def test_A4_cookie_de_session_lax_et_httponly(client):
    app = client.application
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    cookie = client.get("/").headers.get("Set-Cookie", "")
    assert "SameSite=Lax" in cookie and "HttpOnly" in cookie


def test_A4_secret_key_obligatoire_en_production():
    import config as vistora
    with pytest.raises(RuntimeError):
        vistora.secret_key_from({"VISTORA_ENV": "production"})
    with pytest.raises(RuntimeError):
        vistora.secret_key_from({"VISTORA_ENV": "production", "SECRET_KEY": "  "})
    assert vistora.secret_key_from({"VISTORA_ENV": "production", "SECRET_KEY": "abc"}) == "abc"


def test_A4_pas_de_cle_en_dur_en_developpement():
    import config as vistora
    a, b = vistora.secret_key_from({}), vistora.secret_key_from({})
    assert a != b and len(a) >= 32 and "dev-vistora" not in a      # aléatoire, jamais la valeur historique


def test_A4_debug_pilote_par_variable_denvironnement():
    import config as vistora
    assert vistora.debug_from({}) is False                       # par défaut : désactivé
    assert vistora.debug_from({"VISTORA_DEBUG": "0"}) is False
    assert vistora.debug_from({"VISTORA_DEBUG": "1"}) is True


def test_A4_dotenv_nécrase_pas_lenvironnement(tmp_path, monkeypatch):
    import config as vistora
    env = tmp_path / ".env"
    env.write_text("# commentaire\nA4_TEST_X=depuis_fichier\nA4_TEST_Y='quote'\n", encoding="utf-8")
    monkeypatch.setenv("A4_TEST_X", "deja_defini")
    monkeypatch.delenv("A4_TEST_Y", raising=False)
    vistora.load_dotenv(str(env))
    import os
    assert os.environ["A4_TEST_X"] == "deja_defini" and os.environ["A4_TEST_Y"] == "quote"
    monkeypatch.delenv("A4_TEST_Y")
