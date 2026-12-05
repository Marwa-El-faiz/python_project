@echo off
REM Lance Vistora sous Windows : double-clic sur ce fichier.
cd /d "%~dp0"
if not exist venv (
  echo Creation de l'environnement Python...
  python -m venv venv || (echo Python est introuvable : installez Python 3.13 depuis python.org & pause & exit /b 1)
  call venv\Scripts\activate
  pip install -r requirements.txt || (echo Echec de l'installation des dependances & pause & exit /b 1)
) else (
  call venv\Scripts\activate
)
if not exist .env copy .env.example .env >nul
if not exist database\products.db python database\init_db.py
python database\migrate.py
REM Etape optionnelle : lancer.bat --demo  (donnees de demonstration pour les graphiques)
if /i "%1"=="--demo" python tools\seed_demo_analytics.py
echo.
echo Vistora demarre : ouvrez http://127.0.0.1:5000  (Ctrl+C pour arreter)
python app.py
pause
