"""Comptes : inscription, connexion (avec limite de tentatives), déconnexion, espace client."""
import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from config import LOGIN_MAX_FAILS, LOGIN_MAX_FAILS_IP, LOGIN_WINDOW, MA_CITIES, RESET_TOKEN_MINUTES
from checkout import utc_now
from db import audit, get_db

bp = Blueprint("auth", __name__)


def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
        if g.user is not None and not g.user["is_active"]:          # v3 : compte désactivé pendant la session -> déconnecté
            session.clear()
            g.user = None
    return g.user


def admin_role(user):
    """'super', 'manager' ou None (client). Un administrateur sans rôle précisé (comptes d'avant la v3) est super-administrateur."""
    if not user or not user["is_admin"]:
        return None
    return user["admin_role"] if user["admin_role"] in ("super", "manager") else "super"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify(login=url_for("auth.login", next=request.referrer or "/")), 401
            flash("Connectez-vous pour continuer.", "error")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view=None, *, super_only=False):
    """Réservé aux comptes administrateurs : visiteur -> page de connexion, client ordinaire -> erreur 403.
    `super_only=True` : réservé au super-administrateur (le gestionnaire reçoit une erreur 403)."""
    def decorate(v):
        @wraps(v)
        @login_required
        def wrapped(*args, **kwargs):
            role = admin_role(current_user())
            if role is None:
                abort(403, "Cet espace est réservé aux administrateurs.")
            if super_only and role != "super":
                abort(403, "Cette page est réservée au super-administrateur.")
            return v(*args, **kwargs)
        return wrapped
    return decorate(view) if view else decorate


def safe_next(target):
    """N'accepte que des chemins internes (évite les redirections vers un autre site)."""
    return target if target and target.startswith("/") and not target.startswith("//") else url_for("catalog.home")


# Échecs de connexion récents : {clé: [horodatages]}. En mémoire (un seul processus, suffisant pour ce projet) ;
# repart de zéro au redémarrage. Derrière un proxy, remote_addr serait celle du proxy.
LOGIN_FAILURES = {}


def _now():
    return time.time()


def _recent_failures(key):
    limit = _now() - LOGIN_WINDOW
    recent = [t for t in LOGIN_FAILURES.get(key, []) if t > limit]
    if recent:
        LOGIN_FAILURES[key] = recent
    else:
        LOGIN_FAILURES.pop(key, None)
    return recent


def login_blocked(ip, email):
    return (len(_recent_failures(("ip", ip))) >= LOGIN_MAX_FAILS_IP
            or len(_recent_failures(("ip+email", ip, email))) >= LOGIN_MAX_FAILS)


def record_login_failure(ip, email):
    for key in (("ip", ip), ("ip+email", ip, email)):
        LOGIN_FAILURES.setdefault(key, []).append(_now())


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or "@" not in email or len(password) < 6:
            flash("Renseignez un nom, un e-mail valide et un mot de passe de 6 caractères minimum.", "error")
        elif get_db().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            flash("Un compte existe déjà avec cet e-mail.", "error")
        else:
            db = get_db()
            cur = db.execute("INSERT INTO users (name, email, password_hash) VALUES (?,?,?)",
                             (name, email, generate_password_hash(password)))
            db.commit()
            session.clear()
            session["user_id"] = cur.lastrowid
            flash("Marhba bik ! Votre compte est créé.", "ok")
            return redirect(safe_next(request.args.get("next")))
    return render_template("auth.html", mode="register", next=request.args.get("next", ""))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        ip = request.remote_addr or "?"
        if login_blocked(ip, email):          # message neutre : ne dit pas si l'e-mail existe
            flash("Trop de tentatives de connexion. Réessayez dans quelques minutes.", "error")
            return render_template("auth.html", mode="login", next=request.args.get("next", "")), 429
        row = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row and check_password_hash(row["password_hash"], request.form.get("password", "")):
            if not row["is_active"]:
                flash("Ce compte est désactivé. Contactez l'administration de la boutique.", "error")
                return render_template("auth.html", mode="login", next=request.args.get("next", "")), 403
            LOGIN_FAILURES.pop(("ip+email", ip, email), None)
            session.clear()
            session["user_id"] = row["id"]
            db = get_db()
            db.execute("UPDATE users SET last_login = ? WHERE id = ?", (utc_now(), row["id"]))
            if row["is_admin"]:
                audit(db, row["email"], "connexion à l'administration")
            db.commit()
            target = safe_next(request.args.get("next"))
            if row["is_admin"] and not target.startswith("/admin"):       # v3 : un administrateur arrive dans son espace, pas dans la boutique
                target = url_for("admin.dashboard")
            return redirect(target)
        record_login_failure(ip, email)
        flash("E-mail ou mot de passe incorrect.", "error")
    return render_template("auth.html", mode="login", next=request.args.get("next", ""))


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("catalog.home"))


@bp.route("/account")
@login_required
def account():
    db, uid = get_db(), current_user()["id"]
    alerts = db.execute("""SELECT a.notified_at, p.id, p.name, p.stock FROM stock_alerts a JOIN products p ON p.id = a.product_id
                           WHERE a.user_id = ? ORDER BY a.created_at DESC""", (uid,)).fetchall()
    return render_template("account.html", alerts=alerts)


# ----------------------------------------------------------------------------- profil
@bp.route("/account/profile", methods=["GET", "POST"])
@login_required
def profile():
    user, errors = current_user(), []
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:80]
        current, new = request.form.get("current_password", ""), request.form.get("new_password", "")
        if len(name) < 2:
            errors.append("Indiquez votre nom.")
        if new or current:
            if not check_password_hash(user["password_hash"], current):
                errors.append("Le mot de passe actuel est incorrect.")
            elif len(new) < 6:
                errors.append("Le nouveau mot de passe doit faire 6 caractères minimum.")
        if not errors:
            db = get_db()
            db.execute("UPDATE users SET name = ? WHERE id = ?", (name, user["id"]))
            if new:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user["id"]))
            db.commit()
            flash("Profil mis à jour." + (" Mot de passe changé." if new else ""), "ok")
            return redirect(url_for("auth.profile"))
    return render_template("profile.html", errors=errors), (400 if errors else 200)


# ----------------------------------------------------------------------------- carnet d'adresses
PHONE = re.compile(r"^\+?[0-9 ]{8,16}$")


@bp.route("/account/addresses", methods=["GET", "POST"])
@login_required
def addresses():
    db, uid, errors, values = get_db(), current_user()["id"], [], {}
    if request.method == "POST":
        values = {k: request.form.get(k, "").strip()[:120] for k in ("label", "full_name", "address", "city", "phone")}
        city = next((c for c in MA_CITIES if c.lower() == values["city"].lower()), None)
        if len(values["full_name"]) < 2 or len(values["address"]) < 5:
            errors.append("Indiquez un nom et une adresse complets.")
        if not city:
            errors.append("Choisissez une ville de la liste.")
        if not PHONE.match(values["phone"]):
            errors.append("Indiquez un numéro de téléphone valide.")
        if not errors:
            first = not db.execute("SELECT 1 FROM addresses WHERE user_id = ?", (uid,)).fetchone()
            db.execute("INSERT INTO addresses (user_id, label, full_name, address, city, phone, is_default) VALUES (?,?,?,?,?,?,?)",
                       (uid, values["label"] or "Domicile", values["full_name"], values["address"], city, values["phone"], int(first)))
            db.commit()
            flash("Adresse enregistrée.", "ok")
            return redirect(url_for("auth.addresses"))
    rows = db.execute("SELECT * FROM addresses WHERE user_id = ? ORDER BY is_default DESC, id", (uid,)).fetchall()
    return render_template("addresses.html", addresses=rows, errors=errors, values=values, cities=MA_CITIES), (400 if errors else 200)


@bp.route("/account/addresses/<int:aid>/<action>", methods=["POST"])
@login_required
def address_action(aid, action):
    db, uid = get_db(), current_user()["id"]
    if not db.execute("SELECT 1 FROM addresses WHERE id = ? AND user_id = ?", (aid, uid)).fetchone():
        abort(404)
    if action == "delete":
        was_default = db.execute("SELECT is_default FROM addresses WHERE id = ?", (aid,)).fetchone()[0]
        db.execute("DELETE FROM addresses WHERE id = ?", (aid,))
        if was_default:                                   # une autre adresse devient la principale
            db.execute("UPDATE addresses SET is_default = 1 WHERE id = (SELECT MIN(id) FROM addresses WHERE user_id = ?)", (uid,))
        flash("Adresse supprimée.", "ok")
    elif action == "default":
        db.execute("UPDATE addresses SET is_default = (id = ?) WHERE user_id = ?", (aid, uid))
        flash("Adresse par défaut mise à jour.", "ok")
    else:
        abort(404)
    db.commit()
    return redirect(url_for("auth.addresses"))


# ----------------------------------------------------------------------------- mot de passe oublié
def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def utc_str(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def make_reset_token(db, user_id, now=None):
    """Crée un jeton à usage unique (30 min). Seule son empreinte est stockée ; l'ancien jeton non utilisé est invalidé."""
    now = now or datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL", (user_id,))
    db.execute("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (?,?,?)",
               (user_id, token_hash(token), utc_str(now + timedelta(minutes=RESET_TOKEN_MINUTES))))
    db.commit()
    return token


def valid_reset(db, token, now=None):
    now = utc_str(now or datetime.now(timezone.utc))
    return db.execute("SELECT * FROM password_resets WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
                      (token_hash(token), now)).fetchone()


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Aucun e-mail n'est envoyé dans cette démonstration : le lien est écrit dans logs/vistora.log (et affiché à l'écran si
    VISTORA_SHOW_RESET_LINK=1, jamais en production). La réponse est identique que l'e-mail existe ou non."""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        db = get_db()
        row = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        link = None
        if row:
            link = url_for("auth.reset", token=make_reset_token(db, row["id"]), _external=True)
            current_app.logger.warning("Lien de réinitialisation du mot de passe pour %s : %s", email, link)
            current_app.config.setdefault("RESET_LINKS", []).append((email, link))      # lu par les tests, jamais affiché par défaut
        flash("Si cette adresse est connue, un lien de réinitialisation a été préparé (valable %d minutes)." % RESET_TOKEN_MINUTES, "ok")
        shown = link if (link and current_app.config.get("SHOW_RESET_LINK")) else None
        return render_template("forgot.html", shown_link=shown, sent=True)
    return render_template("forgot.html", shown_link=None, sent=False)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    db = get_db()
    row = valid_reset(db, token)
    if not row:
        flash("Ce lien est invalide ou a expiré. Refaites une demande.", "error")
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < 6:
            flash("Le mot de passe doit faire 6 caractères minimum.", "error")
        else:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(password), row["user_id"]))
            db.execute("UPDATE password_resets SET used_at = ? WHERE id = ?", (utc_str(datetime.now(timezone.utc)), row["id"]))
            db.commit()
            session.clear()
            flash("Mot de passe changé : connectez-vous avec le nouveau.", "ok")
            return redirect(url_for("auth.login"))
    return render_template("reset.html", token=token)
