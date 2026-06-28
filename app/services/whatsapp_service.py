"""
Servicio de envío WhatsApp via Twilio Programmable Messaging.

WhatsApp usa la misma API de Twilio que SMS, con dos diferencias:
  1. Los números llevan el prefijo 'whatsapp:' (ej: whatsapp:+12145551234)
  2. Mensajes SALIENTES (Heyser → cliente, sin sesión activa) requieren
     un Content Template aprobado por Meta.

Estado actual del sistema:
  - Desarrollo: usa Twilio Sandbox para WhatsApp (sin template aprobado)
  - Producción: requiere template aprobado en Twilio Console → Meta
    Registrar en: https://console.twilio.com/us1/develop/sms/whatsapp/templates

El flujo de español usa WhatsApp preferido y SMS como fallback.
"""

import logging
from datetime import datetime, timezone

from twilio.base.exceptions import TwilioRestException

from app.config import get_settings
from app.models.message import (
    Message,
    MessageChannel,
    MessageRepository,
    MessageStatus,
    MessageType,
)
from app.services.sms_service import _get_client, send_sms

logger = logging.getLogger(__name__)


def send_whatsapp(
    to_phone: str,
    body: str,
    message_type: MessageType,
    job_id: int | None = None,
    lead_id: int | None = None,
) -> Message:
    """
    Envía un mensaje WhatsApp y registra el resultado en la base de datos.

    Args:
        to_phone:     Número destino en formato E.164 (SIN prefijo whatsapp:).
                      El prefijo se agrega internamente.
        body:         Texto del mensaje.
        message_type: Tipo de mensaje para clasificación en el log.
        job_id:       ID del trabajo relacionado (opcional).
        lead_id:      ID del lead relacionado (opcional).

    Returns:
        Message con status actualizado (sent o failed).
    """
    cfg            = get_settings()
    to_whatsapp    = f"whatsapp:{to_phone}"
    from_whatsapp  = cfg.twilio_whatsapp_number  # ya tiene el prefijo en .env

    msg = MessageRepository.create(
        Message(
            to_phone=to_phone,
            channel=MessageChannel.WHATSAPP,
            message_type=message_type,
            body=body,
            job_id=job_id,
            lead_id=lead_id,
        )
    )

    try:
        twilio_msg = _get_client().messages.create(
            to=to_whatsapp,
            from_=from_whatsapp,
            body=body,
        )

        MessageRepository.update_status(
            message_id=msg.id,
            status=MessageStatus.SENT,
            twilio_sid=twilio_msg.sid,
            sent_at=datetime.now(timezone.utc),
        )

        logger.info(
            "WhatsApp enviado | to=%s | sid=%s | type=%s",
            to_phone,
            twilio_msg.sid,
            message_type,
        )

    except TwilioRestException as exc:
        MessageRepository.update_status(
            message_id=msg.id,
            status=MessageStatus.FAILED,
            error_message=f"TwilioRestException {exc.code}: {exc.msg}",
        )
        logger.error(
            "WhatsApp fallido | to=%s | type=%s | twilio_code=%s | error=%s",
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
        logger.exception(
            "WhatsApp error inesperado | to=%s | type=%s", to_phone, message_type
        )

    return MessageRepository.get_by_id(msg.id)  # type: ignore[return-value]


def send_whatsapp_with_sms_fallback(
    to_phone: str,
    body_whatsapp: str,
    body_sms: str,
    message_type: MessageType,
    job_id: int | None = None,
    lead_id: int | None = None,
) -> Message:
    """
    Intenta enviar WhatsApp. Si falla, envía SMS como fallback.

    Útil para el flujo en español donde WhatsApp es preferido pero
    no siempre está disponible (número sin WhatsApp activo).
    """
    result = send_whatsapp(
        to_phone=to_phone,
        body=body_whatsapp,
        message_type=message_type,
        job_id=job_id,
        lead_id=lead_id,
    )

    if result.status == MessageStatus.FAILED:
        logger.info(
            "WhatsApp falló, intentando SMS fallback | to=%s", to_phone
        )
        return send_sms(
            to_phone=to_phone,
            body=body_sms,
            message_type=message_type,
            job_id=job_id,
            lead_id=lead_id,
        )

    return result
