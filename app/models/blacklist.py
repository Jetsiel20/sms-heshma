"""
Modelo Blacklist y su repositorio de base de datos.

Blacklist es el registro permanente de números que enviaron STOP.
TCPA Texas exige procesar opt-out inmediatamente y de forma permanente.
Este módulo es la única fuente de verdad para saber si un número puede recibir SMS.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.database import get_connection

logger = logging.getLogger(__name__)


class OptOutChannel(StrEnum):
    SMS       = "sms"       # cliente respondió STOP por SMS
    WHATSAPP  = "whatsapp"  # cliente respondió STOP por WhatsApp
    PHONE     = "phone"     # Heyser lo agregó manualmente (petición por teléfono)
    WEB       = "web"       # formulario en el sitio web


@dataclass
class BlacklistEntry:
    """Un número en la lista de exclusión permanente."""

    phone: str
    opt_out_channel: OptOutChannel
    opt_out_at: datetime | None = None
    confirmation_sent: bool = False
    id: int | None = None


class BlacklistRepository:
    """
    Acceso a datos para Blacklist.
    is_blocked() es el método más crítico — se llama antes de cada envío.
    """

    @staticmethod
    def is_blocked(phone: str) -> bool:
        """
        Verifica si un número está en la blacklist.
        Siempre consultar DB fresca — nunca cachear esta verificación.
        """
        row = get_connection().execute(
            "SELECT id FROM blacklist WHERE phone = ?", (phone,)
        ).fetchone()
        return row is not None

    @staticmethod
    def add(phone: str, channel: OptOutChannel) -> BlacklistEntry:
        """
        Agrega un número a la blacklist.
        Si ya existe, actualiza el canal y la fecha (pueden cambiar de canal).
        Retorna la entrada creada o existente.
        """
        conn = get_connection()
        conn.execute(
            """
            INSERT INTO blacklist (phone, opt_out_channel)
            VALUES (?, ?)
            ON CONFLICT(phone) DO UPDATE SET
                opt_out_channel = excluded.opt_out_channel,
                opt_out_at      = strftime('%Y-%m-%dT%H:%M:%S', 'now'),
                confirmation_sent = 0
            """,
            (phone, str(channel)),
        )
        conn.commit()
        logger.warning("STOP procesado | phone=%s | channel=%s", phone, channel)
        return BlacklistRepository.get_by_phone(phone)  # type: ignore[return-value]

    @staticmethod
    def mark_confirmation_sent(phone: str) -> None:
        """Marca que el SMS de confirmación de baja ya fue enviado."""
        conn = get_connection()
        conn.execute(
            "UPDATE blacklist SET confirmation_sent = 1 WHERE phone = ?",
            (phone,),
        )
        conn.commit()
        logger.debug("Confirmación de baja marcada | phone=%s", phone)

    @staticmethod
    def get_by_phone(phone: str) -> BlacklistEntry | None:
        row = get_connection().execute(
            "SELECT * FROM blacklist WHERE phone = ?", (phone,)
        ).fetchone()
        return _row_to_entry(row) if row else None

    @staticmethod
    def list_all(limit: int = 100) -> list[BlacklistEntry]:
        """Retorna todos los números bloqueados, más recientes primero."""
        rows = get_connection().execute(
            "SELECT * FROM blacklist ORDER BY opt_out_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_entry(r) for r in rows]

    @staticmethod
    def remove(phone: str) -> bool:
        """Elimina un número de la blacklist. Retorna True si existía."""
        conn = get_connection()
        cursor = conn.execute("DELETE FROM blacklist WHERE phone = ?", (phone,))
        conn.commit()
        removed = cursor.rowcount > 0
        if removed:
            logger.warning("Número removido de blacklist | phone=%s", phone)
        return removed

    @staticmethod
    def list_pending_confirmations() -> list[BlacklistEntry]:
        """Números que aún no recibieron el SMS de confirmación de baja."""
        rows = get_connection().execute(
            "SELECT * FROM blacklist WHERE confirmation_sent = 0"
        ).fetchall()
        return [_row_to_entry(r) for r in rows]


def _row_to_entry(row: sqlite3.Row) -> BlacklistEntry:
    return BlacklistEntry(
        id=row["id"],
        phone=row["phone"],
        opt_out_channel=OptOutChannel(row["opt_out_channel"]),
        opt_out_at=datetime.fromisoformat(row["opt_out_at"]),
        confirmation_sent=bool(row["confirmation_sent"]),
    )
