"""
Gestión de conexión SQLite y schema de la base de datos.

- Thread-local connection: cada hilo tiene su propia conexión
- WAL mode: permite lecturas concurrentes (cron job + Flask al mismo tiempo)
- Foreign keys: activadas explícitamente (SQLite las deshabilita por defecto)
- init_db(): idempotente, crea tablas e índices si no existen
"""

import logging
import sqlite3
import threading

from app.config import get_settings

logger = logging.getLogger(__name__)

_local = threading.local()


def get_connection() -> sqlite3.Connection:
    """
    Retorna la conexión SQLite del hilo actual.
    Crea una nueva conexión si no existe para este hilo.
    """
    if not hasattr(_local, "conn") or _local.conn is None:
        settings = get_settings()
        db_path = _parse_sqlite_path(settings.database_url)
        conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")   # lectura concurrente cron+Flask
        conn.execute("PRAGMA foreign_keys=ON")    # integridad referencial
        conn.execute("PRAGMA busy_timeout=5000")  # 5s de espera si DB está bloqueada
        _local.conn = conn
        logger.debug("Nueva conexión SQLite abierta | db=%s", db_path)
    return _local.conn


def close_connection() -> None:
    """Cierra la conexión del hilo actual. Llamar al final de cada request."""
    if hasattr(_local, "conn") and _local.conn is not None:
        _local.conn.close()
        _local.conn = None
        logger.debug("Conexión SQLite cerrada")


def _parse_sqlite_path(database_url: str) -> str:
    """
    Extrae el path del archivo desde una URL SQLite.

    sqlite:///heshma.db        → heshma.db  (relativo al CWD)
    sqlite:////abs/path/db     → /abs/path/db (absoluto)
    """
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError(
            f"Solo SQLite soportado en esta versión. "
            f"URL recibida: {database_url!r}"
        )
    return database_url[len(prefix):]


def init_db() -> None:
    """
    Crea todas las tablas e índices si no existen.
    Seguro para ejecutar múltiples veces (idempotente).
    """
    conn = get_connection()

    conn.executescript("""
        -- --------------------------------------------------------
        -- customers: clientes únicos, deduplicados por teléfono
        -- --------------------------------------------------------
        CREATE TABLE IF NOT EXISTS customers (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            phone      TEXT    NOT NULL UNIQUE,
            name       TEXT    NOT NULL,
            language   TEXT    NOT NULL DEFAULT 'en',
            created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            updated_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now'))
        );

        -- --------------------------------------------------------
        -- jobs: trabajos HVAC completados por Heyser
        -- scheduled_at: cuándo enviar el SMS de reseña (UTC)
        -- reminder_at:  cuándo enviar el recordatorio (UTC, null hasta 1er envío)
        -- status:       pending | sent | reminded | completed | opted_out | cancelled
        -- --------------------------------------------------------
        CREATE TABLE IF NOT EXISTS jobs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id  INTEGER NOT NULL,
            service      TEXT    NOT NULL,
            scheduled_at TEXT    NOT NULL,
            reminder_at  TEXT,
            status       TEXT    NOT NULL DEFAULT 'pending',
            notes        TEXT,
            completed_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            created_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        );

        -- --------------------------------------------------------
        -- leads: prospectos de Facebook Ads (pre-clientes)
        -- zapier_lead_id: ID único de Facebook para evitar duplicados
        -- status:         pending | contacted | converted | opted_out | duplicate
        -- --------------------------------------------------------
        CREATE TABLE IF NOT EXISTS leads (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            phone            TEXT    NOT NULL,
            name             TEXT    NOT NULL,
            language         TEXT    NOT NULL DEFAULT 'en',
            service_interest TEXT,
            source           TEXT    NOT NULL DEFAULT 'facebook',
            scheduled_at     TEXT    NOT NULL,
            status           TEXT    NOT NULL DEFAULT 'pending',
            zapier_lead_id   TEXT    UNIQUE,
            created_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now'))
        );

        -- --------------------------------------------------------
        -- messages: log inmutable de todo lo enviado via Twilio
        -- channel:       sms | whatsapp
        -- message_type:  lead_followup | review_request | reminder | optout_confirm
        -- status:        queued | sent | delivered | failed
        -- --------------------------------------------------------
        CREATE TABLE IF NOT EXISTS messages (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            to_phone      TEXT    NOT NULL,
            channel       TEXT    NOT NULL,
            message_type  TEXT    NOT NULL,
            body          TEXT    NOT NULL,
            twilio_sid    TEXT,
            status        TEXT    NOT NULL DEFAULT 'queued',
            error_message TEXT,
            job_id        INTEGER,
            lead_id       INTEGER,
            sent_at       TEXT,
            created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            FOREIGN KEY (job_id)  REFERENCES jobs(id),
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );

        -- --------------------------------------------------------
        -- blacklist: números que enviaron STOP — permanente, TCPA
        -- opt_out_channel: por qué canal llegó el opt-out (sms | whatsapp | web | phone)
        -- confirmation_sent: si ya se envió el SMS de confirmación de baja
        -- --------------------------------------------------------
        CREATE TABLE IF NOT EXISTS blacklist (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            phone             TEXT    NOT NULL UNIQUE,
            opt_out_channel   TEXT    NOT NULL DEFAULT 'sms',
            opt_out_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            confirmation_sent INTEGER NOT NULL DEFAULT 0
        );

        -- --------------------------------------------------------
        -- Índices — optimizan las consultas del cron_worker.py
        -- --------------------------------------------------------
        CREATE INDEX IF NOT EXISTS idx_jobs_status_scheduled
            ON jobs (status, scheduled_at);

        CREATE INDEX IF NOT EXISTS idx_leads_status_scheduled
            ON leads (status, scheduled_at);

        CREATE INDEX IF NOT EXISTS idx_blacklist_phone
            ON blacklist (phone);

        CREATE INDEX IF NOT EXISTS idx_messages_job_id
            ON messages (job_id);

        CREATE INDEX IF NOT EXISTS idx_messages_lead_id
            ON messages (lead_id);
    """)

    conn.commit()
    logger.info("Base de datos inicializada | tablas y índices listos")
