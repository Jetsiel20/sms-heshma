"""
Rutas del dashboard web para Heyser.

Auth: sesión Flask con contraseña única desde .env (DASHBOARD_PASSWORD).
Sin roles, sin registro — acceso único para el CEO.
"""

import hmac
import logging
import time
from functools import wraps

from flask import (
    Blueprint,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.config import get_settings

logger = logging.getLogger(__name__)

dashboard_bp = Blueprint("dashboard", __name__, template_folder="../templates")


# ---------------------------------------------------------------------------
# Decorador de autenticación
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("dashboard.login"))
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------

@dashboard_bp.route("/")
def index():
    if session.get("authenticated"):
        return redirect(url_for("dashboard.main"))
    return redirect(url_for("dashboard.login"))


@dashboard_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("authenticated"):
        return redirect(url_for("dashboard.main"))

    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        if hmac.compare_digest(password, get_settings().dashboard_password):
            session["authenticated"] = True
            session.permanent = False
            logger.info("Login exitoso | ip=%s", request.remote_addr)
            return redirect(url_for("dashboard.main"))
        else:
            time.sleep(1)   # ralentiza brute force a 1 intento/segundo
            error = "Contraseña incorrecta"
            logger.warning("Login fallido | ip=%s", request.remote_addr)

    return render_template("login.html", error=error)


@dashboard_bp.route("/dashboard")
@login_required
def main():
    return render_template("dashboard.html")


@dashboard_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("dashboard.login"))
