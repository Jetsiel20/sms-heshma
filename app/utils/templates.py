"""
Templates de mensajes SMS y WhatsApp.

Reglas de diseño:
  - SMS en inglés: máximo 160 chars (1 segmento = $0.0079)
    La review request lleva el link de Google (~87 chars) → 2 segmentos, aceptable.
  - WhatsApp en español: sin límite práctico, tono más cálido y personal.
  - Todos los SMS en inglés incluyen "Reply STOP to unsubscribe" (TCPA obligatorio).
  - Nombres y servicios se capitalizan antes de insertar.

Ningún template hardcodea datos de negocio — todo viene de Settings.
"""

import logging

from app.config import get_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def _title(text: str) -> str:
    """Capitaliza la primera letra de cada palabra."""
    return text.strip().title()


def _check_sms_length(body: str, template_name: str) -> None:
    """Advierte si un SMS supera 160 chars (será cobrado como 2 segmentos)."""
    if len(body) > 160:
        logger.warning(
            "SMS multi-segmento | template=%s | chars=%d (>160)",
            template_name,
            len(body),
        )


# ---------------------------------------------------------------------------
# LEAD FOLLOW-UP — respuesta inmediata a leads de Facebook Ads
# ---------------------------------------------------------------------------

def lead_followup_en(name: str, service_interest: str | None = None) -> str:
    """
    SMS en inglés para leads de Facebook. Objetivo: < 160 chars.
    Personalizado con nombre del lead y servicio solicitado.
    """
    cfg          = get_settings()
    service_part = f"your {_title(service_interest)} request" if service_interest else "your service request"
    body = (
        f"Hi {_title(name)}! This is {cfg.business_owner} from {cfg.business_name}. "
        f"Got {service_part}! I'll call you in ~30 min. "
        f"{cfg.business_phone} "
        f"Reply STOP to unsubscribe."
    )
    _check_sms_length(body, "lead_followup_en")
    return body


def lead_followup_es(name: str, service_interest: str | None = None) -> str:
    """
    WhatsApp en español para leads. Sin límite estricto de chars.
    Tono más personal y cálido para mercado latino en Texas.
    """
    cfg          = get_settings()
    service_part = f"tu solicitud de {_title(service_interest)}" if service_interest else "tu solicitud de servicio"
    return (
        f"Hola {_title(name)}! Soy {cfg.business_owner} de {cfg.business_name}. "
        f"Recibí {service_part}. "
        f"Te llamo en unos 30 minutos! "
        f"{cfg.business_phone}"
    )


# ---------------------------------------------------------------------------
# REVIEW REQUEST — solicitud de reseña Google (45 min post-servicio)
# ---------------------------------------------------------------------------

def review_request_en(name: str, service: str) -> str:
    """
    SMS en inglés para solicitar reseña Google.
    Incluye link directo → supera 160 chars (2 segmentos, aceptable).
    """
    cfg  = get_settings()
    body = (
        f"Hi {_title(name)}! This is {cfg.business_owner} from {cfg.business_name}. "
        f"Glad we got your {_title(service)} sorted today! "
        f"60-sec Google review means the world to us: {cfg.google_review_link} "
        f"Thanks! Reply STOP to unsubscribe."
    )
    _check_sms_length(body, "review_request_en")
    return body


def review_request_es(name: str, service: str) -> str:
    """
    WhatsApp en español para solicitar reseña Google.
    """
    cfg = get_settings()
    return (
        f"Hola {_title(name)}! Soy {cfg.business_owner} de {cfg.business_name}. "
        f"Me da gusto que quedaron con el {_title(service)} funcionando! "
        f"Si puedes dejarnos una reseña en Google nos ayudas muchísimo: "
        f"{cfg.google_review_link} "
        f"Gracias! — {cfg.business_owner} {cfg.business_phone}"
    )


# ---------------------------------------------------------------------------
# REMINDER — recordatorio 24h si no hubo respuesta (máximo 1)
# ---------------------------------------------------------------------------

def reminder_en(name: str, service: str) -> str:
    """
    SMS en inglés de recordatorio. Tono más suave, sin presión.
    """
    cfg  = get_settings()
    body = (
        f"Hi {_title(name)}, {cfg.business_owner} from {cfg.business_name} again. "
        f"Just a gentle reminder about your {_title(service)} — "
        f"a quick Google review helps us a lot: {cfg.google_review_link} "
        f"No worries if not! Reply STOP to unsubscribe."
    )
    _check_sms_length(body, "reminder_en")
    return body


def reminder_es(name: str, service: str) -> str:
    """
    WhatsApp en español de recordatorio.
    """
    cfg = get_settings()
    return (
        f"Hola {_title(name)}, {cfg.business_owner} de {cfg.business_name} de nuevo. "
        f"Solo quería recordarte que si tienes un momento para dejarnos una reseña "
        f"sobre el {_title(service)} nos ayudaría mucho: "
        f"{cfg.google_review_link} "
        f"No hay problema si no puedes! Gracias."
    )


# ---------------------------------------------------------------------------
# OPT-OUT CONFIRMATION — confirmación de baja (TCPA: 1 mensaje permitido)
# ---------------------------------------------------------------------------

def optout_confirm_en() -> str:
    """
    Confirmación de baja en inglés. Sin contenido promocional (TCPA).
    Máximo 160 chars.
    """
    cfg  = get_settings()
    body = (
        f"You've been unsubscribed from {cfg.business_name} messages. "
        f"No more texts from us. "
        f"Questions? Call {cfg.business_phone}."
    )
    _check_sms_length(body, "optout_confirm_en")
    return body


