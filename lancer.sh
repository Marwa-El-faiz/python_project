#!/usr/bin/env bash
# Lance Vistora sous Linux / macOS :  bash lancer.sh
cd "$(dirname "$0")"
[ -d venv ] || { python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt; }
. venv/bin/activate
[ -f .env ] || cp .env.example .env
[ -f database/products.db ] || python database/init_db.py     # première installation : crée la base vide (sans produits)
python database/migrate.py
[ "$1" = "--demo" ] && python tools/seed_demo_analytics.py     # étape optionnelle : bash lancer.sh --demo
echo "Vistora démarre : http://127.0.0.1:5000"
python app.py
