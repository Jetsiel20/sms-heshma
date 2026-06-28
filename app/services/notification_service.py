"""
notification_service.py — Alertas internas al dueño del negocio.

Envía SMS al BUSINESS_PHONE (Heyser) cuando ocurren eventos clave:
  - Nuevo lead de Facebook Ads
  - Cliente responde a un SMS/WhatsApp (non-STOP)

No sujetas a TCPA — son comunicaciones internas del negocio consigo mismo.
Siempre silenciosas en caso de error — nunca interrumpen el flujo principal.
"""

import logging

from app.config import get_settings
from app.models.message import MessageType
from app.services.sms_service import send_sms

logger = logging.getLogger(__name__)


def notify_new_lead(phone: str, name: str, service: str | None = None) -> None:
    """SMS a Heyser cuando llega un nuevo lead de Facebook."""
    service_part = f" — {service}" if service else ""
    body = f"New lead: {name} ({phone}){service_part}. SMS sent. Call within 30 min."
    _alert(body)


def notify_client_reply(from_phone: str, body: str) -> None:
    """SMS a Heyser cuando un cliente responde algo distinto a STOP."""
    preview = body[:100]
    alert = f"{from_phone} replied: \"{preview}\""
    _alert(alert)


def _alert(body: str) -> None:
    """Envío silencioso al BUSINESS_PHONE. Nunca interrumpe el flujo principal."""
    cfg = get_settings()
    try:
        send_sms(
            to_phone=cfg.business_phone,
            body=body,
            message_type=MessageType.INTERNAL_ALERT,
        )
        logger.debug("Alerta interna enviada | %.60s", body)
    except Exception:
        logger.exception("Alerta interna fallida — flujo principal no afectado")
