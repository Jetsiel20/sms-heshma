"""
Application factory para Heshma SMS Automation System.

Único punto de entrada para crear la instancia Flask.
Permite múltiples instancias con distintas configuraciones (prod, test).
"""

import logging

from flask import Flask, Response

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> Flask:
    """
    Crea y configura la aplicación Flask.

    Args:
        settings: Instancia de Settings. Si es None, carga desde .env.
                  Pasar settings explícito en tests para aislar configuración.

    Returns:
        Instancia Flask configurada y lista para usar.
    """
    cfg = settings or get_settings()

    _configure_logging(cfg.log_level)

    app = Flask(__name__, instance_relative_config=False)
    _configure_flask(app, cfg)

    # Inicializar DB y crear tablas si no existen
    from app.database import close_connection, init_db

    with app.app_context():
        init_db()

    # Cerrar conexión DB al final de cada request (thread-local cleanup)
    app.teardown_appcontext(lambda _: close_connection())

    # Blueprint API
    from app.api.routes import api_bp
    app.register_blueprint(api_bp, url_prefix="/api/v1")

    # Blueprint Dashboard
    from app.dashboard.routes import dashboard_bp
    app.register_blueprint(dashboard_bp)

    # Security headers en cada respuesta
    @app.after_request
    def set_security_headers(response: Response) -> Response:
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if cfg.is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    logger.info(
        "App iniciada | env=%s | db=%s | tz=%s",
        cfg.flask_env,
        cfg.database_url,
        cfg.timezone,
    )
    return app


def _configure_flask(app: Flask, cfg: Settings) -> None:
    """Transfiere la configuración tipada al dict de Flask."""
    app.config.update(
        SECRET_KEY=cfg.secret_key,
        TESTING=cfg.is_testing,
        SETTINGS=cfg,
        SESSION_COOKIE_SECURE=cfg.is_production,   # HTTPS-only en prod
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",             # previene CSRF cross-site
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,        # 5 MB máx. upload CSV
    )


def _configure_logging(log_level: str) -> None:
    """Configura logging estructurado para toda la aplicación."""
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
