"""
Servicio de envío SMS via Twilio Programmable Messaging.

Responsabilidades:
  1. Enviar SMS a través de la API de Twilio
  2. Registrar cada intento en la tabla messages (log inmutable)
  3. Actualizar el status del registro con el resultado de Twilio

Lo que NO hace este servicio:
  - Verificar compliance TCPA — eso es responsabilidad del caller (compliance.py)
  - Decidir QUÉ mensaje enviar — eso es responsabilidad de templates.py
  - Decidir CUÁNDO enviar — eso es responsabilidad de cron_worker.py
"""

import logging
from datetime import datetime, timezone
from functools import lru_cache

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from app.config import get_settings
from app.models.message import (
    Message,
    MessageChannel,
    MessageRepository,
    MessageStatus,
    MessageType,
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_client() -> Client:
    """
    Singleton del cliente Twilio.
    lru_cache garantiza una sola instancia por proceso.
    En tests: limpiar con _get_client.cache_clear() e inyectar mock.
    """
    cfg = get_settings()
    return Client(cfg.twilio_account_sid, cfg.twilio_auth_token)


def send_sms(
    to_phone: str,
    body: str,
    message_type: MessageType,
    job_id: int | None = None,
    lead_id: int | None = None,
) -> Message:
    """
    Envía un SMS y registra el resultado en la base de datos.

    El registro se crea ANTES del envío (status=queued) para garantizar
    que nada se envía sin trazabilidad, incluso si la app crashea.

    Args:
        to_phone:     Destinatario en formato E.164 (+1XXXXXXXXXX).
        body:         Texto del mensaje.
        message_type: Tipo de mensaje para clasificación en el log.
        job_id:       ID del trabajo relacionado (opcional).
        lead_id:      ID del lead relacionado (opcional).

    Returns:
        Message con status actualizado (sent o failed).
    """
    cfg = get_settings()

    # Registro previo al envío — si el proceso muere aquí, tenemos el intento
    msg = MessageRepository.create(
        Message(
            to_phone=to_phone,
            channel=MessageChannel.SMS,
            message_type=message_type,
            body=body,
            job_id=job_id,
            lead_id=lead_id,
        )
    )

    try:
        twilio_msg = _get_client().messages.create(
            to=to_phone,
            from_=cfg.twilio_sms_number,
            body=body,
        )

        MessageRepository.update_status(
            message_id=msg.id,
            status=MessageStatus.SENT,
            twilio_sid=twilio_msg.sid,
            sent_at=datetime.now(timezone.utc),
        )

        logger.info(
            "SMS enviado | to=%s | sid=%s | type=%s | chars=%d",
            to_phone,
            twilio_msg.sid,
            message_type,
            len(body),
        )

    except TwilioRestException as exc:
        MessageRepository.update_status(
            message_id=msg.id,
            status=MessageStatus.FAILED,
            error_message=f"TwilioRestException {exc.code}: {exc.msg}",
        )
        logger.error(
            "SMS fallido | to=%s | type=%s | twilio_code=%s | error=%s",
            to_phone,
            message_type,
            exc.code,
            exc.msg,
        )

    except Exception as exc:
        MessageRepository.update_status(
            message_id=msg.id,
            status=MessageStatus.FAILED,
            error_message=str(exc),
        )
        logger.exception("SMS error inesperado | to=%s | type=%s", to_phone, message_type)

    return MessageRepository.get_by_id(msg.id)  # type: ignore[return-value]
