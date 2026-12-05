"""Vistora — application web e-commerce avec recherche d'articles par image (CBIR).

app.py ne contient que la création de l'application (config.py, db.py, core.py, blueprints/).
Lancement :  python app.py   puis   http://127.0.0.1:5000
"""
import os

from flask import Flask

import config
import db
from cbir import active as cbir_active
from blueprints import admin, auth, cart, catalog, orders, pages, search
from core import register_core, setup_logging


def create_app(test_config=None):
    config.load_dotenv()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=config.secret_key_from(os.environ),
        MAX_CONTENT_LENGTH=config.MAX_MB * 1024 * 1024 + 4096,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.environ.get("VISTORA_COOKIE_SECURE", "0") == "1",   # à activer derrière HTTPS
        DB_PATH=config.DB_PATH,
        UPLOAD_DIR=config.UPLOAD_DIR,
        DATASET_DIR=config.DATASET_DIR,
        VISUAL_IN_STOCK_ONLY=config.visual_exclude_out_of_stock(os.environ),
        SHOW_RESET_LINK=os.environ.get("VISTORA_SHOW_RESET_LINK", "0") == "1",
    )
    thresholds, problems = config.threshold_settings(os.environ)
    app.config.update(thresholds)
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)
    setup_logging(app, os.environ.get("VISTORA_LOG_DIR", config.LOG_DIR))
    db.init_app(app)
    register_core(app)
    for message in problems:
        app.logger.warning("Réglage ignoré : %s", message)
    for module in (catalog, search, cart, orders, pages, auth, admin):
        app.register_blueprint(module.bp)
    return app


def reloader_enabled(debug, engine=None):
    """A9 : le rechargeur de Flask relance le programme, donc recharge le modèle (lent, gourmand en mémoire).
    Avec le vrai moteur (IS_STUB absent ou False) on le coupe ; le débogueur reste actif. Avec le bouchon, il reste utile."""
    engine = engine or cbir_active.engine()
    return bool(debug) and getattr(engine, "IS_STUB", False)


app = create_app()

if __name__ == "__main__":
    debug = config.debug_from(os.environ)
    app.run(debug=debug, use_reloader=reloader_enabled(debug))
