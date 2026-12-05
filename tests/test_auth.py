"""Comptes : inscription, connexion, déconnexion, accès protégé."""
from conftest import csrf, login, rows


def test_inscription_puis_acces_compte(client, db_path):
    r = client.post("/register", data={"name": "Salma B.", "email": "Salma@Email.ma", "password": "secret123",
                                       "csrf_token": csrf(client, "/register")})
    assert r.status_code == 302
    assert rows(db_path, "SELECT email FROM users WHERE name='Salma B.'") == [("salma@email.ma",)]   # e-mail normalisé
    assert client.get("/account").status_code == 200                                                  # connectée d'office


def test_inscription_email_deja_pris(client):
    r = client.post("/register", data={"name": "X", "email": "yasmine@email.ma", "password": "secret123",
                                       "csrf_token": csrf(client, "/register")})
    assert "existe déjà" in r.get_data(as_text=True)


def test_inscription_mot_de_passe_trop_court(client, db_path):
    client.post("/register", data={"name": "X", "email": "x@x.ma", "password": "123",
                                   "csrf_token": csrf(client, "/register")})
    assert rows(db_path, "SELECT 1 FROM users WHERE email='x@x.ma'") == []


def test_connexion_ok(client):
    assert login(client).status_code == 302


def test_connexion_mauvais_mot_de_passe(client):
    r = login(client, password="faux")
    assert r.status_code == 200 and "incorrect" in r.get_data(as_text=True)


def test_deconnexion(logged):
    assert logged.post("/logout", data={"csrf_token": csrf(logged)}).status_code == 302
    assert logged.get("/account").status_code == 302


def test_mots_de_passe_haches(db_path):
    (h,), = rows(db_path, "SELECT password_hash FROM users WHERE id=1")
    assert "vistora123" not in h


# ------------------------------------------------------------------ A3 : limite de tentatives
def test_A3_blocage_apres_5_echecs_meme_avec_le_bon_mot_de_passe(client):
    for _ in range(5):
        assert login(client, password="faux").status_code == 200       # 5 échecs tolérés
    r = login(client)                                                  # le bon mot de passe est maintenant bloqué
    assert r.status_code == 429
    assert "Trop de tentatives" in r.get_data(as_text=True)
    assert client.get("/account").status_code == 302                   # toujours pas connecté


def test_A3_message_neutre_email_inconnu_ou_connu(client):
    for _ in range(5):
        login(client, email="inconnu@x.ma", password="faux")
    inconnu = login(client, email="inconnu@x.ma", password="faux").get_data(as_text=True)
    for _ in range(5):
        login(client, password="faux")
    connu = login(client, password="faux").get_data(as_text=True)
    assert "Trop de tentatives" in inconnu and "Trop de tentatives" in connu
    assert "existe" not in connu


def test_A3_le_blocage_expire_apres_10_minutes(client, monkeypatch):
    from blueprints import auth as auth_bp
    t = [1000.0]
    monkeypatch.setattr(auth_bp, "_now", lambda: t[0])
    for _ in range(5):
        login(client, password="faux")
    assert login(client).status_code == 429
    t[0] += 10 * 60 + 1
    assert login(client).status_code == 302


def test_A3_un_autre_email_nest_pas_bloque(client, db_path):
    for _ in range(5):
        login(client, email="inconnu@x.ma", password="faux")
    assert login(client).status_code == 302                            # le compte yasmine reste utilisable


def test_A3_limite_par_adresse_ip(client):
    for i in range(20):                                                # 20 e-mails différents depuis la même IP
        login(client, email="u%d@x.ma" % i, password="faux")
    assert login(client).status_code == 429


def test_A3_succes_remet_le_compteur_a_zero(client):
    for _ in range(4):
        login(client, password="faux")
    assert login(client).status_code == 302
    client.post("/logout", data={"csrf_token": csrf(client)})
    for _ in range(4):
        login(client, password="faux")
    assert login(client).status_code == 302
