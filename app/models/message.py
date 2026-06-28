"""
Modelo Message y su repositorio de base de datos.

Message es el log inmutable de todo lo enviado via Twilio.
Nunca se borra — sirve para auditoría, debugging y compliance TCPA.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.database import get_connection

logger = logging.getLogger(__name__)


class MessageChannel(StrEnum):
    SMS       = "sms"
    WHATSAPP  = "whatsapp"


class MessageType(StrEnum):
    LEAD_FOLLOWUP   = "lead_followup"   # respuesta inmediata a lead Facebook
    REVIEW_REQUEST  = "review_request"  # solicitud de reseña Google (45 min post-job)
    REMINDER        = "reminder"        # recordatorio 24h si no hubo respuesta
    OPTOUT_CONFIRM  = "optout_confirm"  # confirmación de baja (TCPA: 1 mensaje permitido)
    INTERNAL_ALERT  = "internal_alert"  # alerta interna al dueño — excluida de stats TCPA


class MessageStatus(StrEnum):
    QUEUED    = "queued"    # creado en DB, aún no enviado
    SENT      = "sent"      # enviado a Twilio exitosamente
    DELIVERED = "delivered" # confirmación de entrega de Twilio (webhook)
    FAILED    = "failed"    # error al enviar


@dataclass
class Message:
    """Log de un mensaje enviado o intentado."""

    to_phone: str
    channel: MessageChannel
    message_type: MessageType
    body: str
    status: MessageStatus = MessageStatus.QUEUED
    twilio_sid: str | None = None
    error_message: str | None = None
    job_id: int | None = None
    lead_id: int | None = None
    sent_at: datetime | None = None
    id: int | None = None
    created_at: datetime | None = None


class MessageRepository:
    """Acceso a datos para Message. El log nunca se modifica, solo se agrega."""

    @staticmethod
    def create(message: Message) -> Message:
        """Inserta un nuevo registro de mensaje. Retorna el Message con id."""
        conn = get_connection()
        cursor = conn.execute(
            """
            INSERT INTO messages
                (to_phone, channel, message_type, body, status,
                 twilio_sid, error_message, job_id, lead_id, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message.to_phone,
                str(message.channel),
                str(message.message_type),
                message.body,
                str(message.status),
                message.twilio_sid,
                message.error_message,
                message.job_id,
                message.lead_id,
                message.sent_at.isoformat() if message.sent_at else None,
            ),
        )
        conn.commit()
        logger.debug(
            "Message registrado | type=%s | to=%s | status=%s",
            message.message_type,
            message.to_phone,
            message.status,
        )
        return MessageRepository.get_by_id(cursor.lastrowid)  # type: ignore[return-value]

    @staticmethod
    def get_by_id(message_id: int) -> Message | None:
        row = get_connection().execute(
            "SELECT * FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        return _row_to_message(row) if row else None

    @staticmethod
    def update_status(
        message_id: int,
        status: MessageStatus,
        twilio_sid: str | None = None,
        error_message: str | None = None,
        sent_at: datetime | None = None,
    ) -> None:
        """Actualiza el status de un mensaje tras el intento de envío."""
        conn = get_connection()
        conn.execute(
            """
            UPDATE messages
            SET status        = ?,
                twilio_sid    = COALESCE(?, twilio_sid),
                error_message = COALESCE(?, error_message),
                sent_at       = COALESCE(?, sent_at)
            WHERE id = ?
            """,
            (
                str(status),
                twilio_sid,
                error_message,
                sent_at.isoformat() if sent_at else None,
                message_id,
            ),
        )
        conn.commit()

    @staticmethod
    def count_sent_for_job(job_id: int) -> int:
        """Cuántos mensajes se han enviado para un job (máx 2 por TCPA)."""
        row = get_connection().execute(
            """
            SELECT COUNT(*) AS total FROM messages
            WHERE job_id = ?
              AND status IN ('sent', 'delivered')
              AND message_type IN ('review_request', 'reminder')
            """,
            (job_id,),
        ).fetchone()
        return row["total"] if row else 0

def _row_to_message(row: sqlite3.Row) -> Message:
    return Message(
        id=row["id"],
        to_phone=row["to_phone"],
        channel=MessageChannel(row["channel"]),
        message_type=MessageType(row["message_type"]),
        body=row["body"],
        status=MessageStatus(row["status"]),
        twilio_sid=row["twilio_sid"],
        error_message=row["error_message"],
        job_id=row["job_id"],
        lead_id=row["lead_id"],
        sent_at=datetime.fromisoformat(row["sent_at"]) if row["sent_at"] else None,
        created_at=datetime.fromisoformat(row["created_at"]),
    )
