"""A13 : page 500 propre et journalisation."""
import os

import core
from blueprints import catalog
from conftest import LOG_DIR


def casse(client, monkeypatch):
    def boom(*a, **k):
        raise ZeroDivisionError("panne-simulee-A13")
    monkeypatch.setattr(catalog, "query_products", boom)
    monkeypatch.setitem(client.application.config, "PROPAGATE_EXCEPTIONS", False)      # restaurés à la fin du test
    monkeypatch.setitem(client.application.config, "TESTING", False)


def test_A13_page_500_propre_sans_details_techniques(client, monkeypatch):
    casse(client, monkeypatch)
    r = client.get("/product/1")
    html = r.get_data(as_text=True)
    assert r.status_code == 500
    assert "Erreur 500" in html and "Retour à l’accueil" in html
    assert "ZeroDivisionError" not in html and "Traceback" not in html and "panne-simulee" not in html


def test_A13_exception_journalisee_dans_le_fichier(client, monkeypatch):
    casse(client, monkeypatch)
    client.get("/product/1")
    with open(os.path.join(LOG_DIR, "vistora.log"), encoding="utf-8") as f:
        log = f.read()
    assert "ZeroDivisionError: panne-simulee-A13" in log and "/product/1" in log


def test_A13_rotation_configuree(client):
    handler = [h for h in client.application.logger.handlers if hasattr(h, "maxBytes")][0]
    assert handler.maxBytes > 0 and handler.backupCount >= 1


def test_A13_setup_logging_ne_duplique_pas_les_handlers(client):
    app = client.application
    avant = len(app.logger.handlers)
    core.setup_logging(app, LOG_DIR)
    assert len(app.logger.handlers) == avant
