"""
Procesamiento de respuestas entrantes de clientes.

Cuando Twilio recibe un SMS/WhatsApp de respuesta, llama al webhook.
Este servicio interpreta esa respuesta y actualiza el estado del sistema.

Lógica de interpretación:
  - STOP / UNSUBSCRIBE / etc. → opt-out inmediato (compliance.py)
  - Cualquier otra respuesta → el cliente interactuó, marcar job como completed
"""

import logging

from app.models.blacklist import OptOutChannel
from app.models.customer import CustomerRepository
from app.models.job import JobRepository, JobStatus
from app.models.lead import LeadRepository, LeadStatus
from app.services.notification_service import notify_client_reply
from app.utils.compliance import STOP_KEYWORDS, process_opt_out

logger = logging.getLogger(__name__)


def process_inbound_sms(from_phone: str, body: str) -> str:
    """
    Procesa un SMS entrante de un cliente o lead.

    Args:
        from_phone: Número del remitente en formato E.164.
        body:       Texto del mensaje recibido.

    Returns:
        Descripción de la acción tomada (para logging en el webhook).
    """
    normalized = body.strip().upper()

    # ------------------------------------------------------------------
    # STOP — opt-out inmediato, prioridad absoluta
    # ------------------------------------------------------------------
    if normalized in STOP_KEYWORDS:
        process_opt_out(from_phone, OptOutChannel.SMS)
        return f"opt_out | phone={from_phone}"

    # ------------------------------------------------------------------
    # Respuesta positiva — buscar el job o lead más reciente y actualizar
    # ------------------------------------------------------------------
    action = _mark_engagement(from_phone, channel="sms")
    notify_client_reply(from_phone, body)
    return action


def process_inbound_whatsapp(from_phone: str, body: str) -> str:
    """
    Procesa un mensaje WhatsApp entrante de un cliente o lead.

    Args:
        from_phone: Número del remitente en formato E.164 (SIN prefijo whatsapp:).
        body:       Texto del mensaje recibido.

    Returns:
        Descripción de la acción tomada.
    """
    normalized = body.strip().upper()

    if normalized in STOP_KEYWORDS:
        process_opt_out(from_phone, OptOutChannel.WHATSAPP)
        return f"opt_out | phone={from_phone}"

    action = _mark_engagement(from_phone, channel="whatsapp")
    notify_client_reply(from_phone, body)
    return action


def _mark_engagement(phone: str, channel: str) -> str:
    """
    Marca el job o lead del número como completado/convertido.

    Estrategia:
      1. Buscar customer por teléfono → buscar su job activo (sent/reminded)
      2. Si no hay job activo → buscar lead en status=contacted por teléfono
      3. Si no se encuentra nada → log y continuar (cliente escribió fuera de contexto)

    Usa queries directas por phone/customer_id para evitar el límite de list_all(20).
    """
    # Intentar actualizar un job de reseña
    customer = CustomerRepository.get_by_phone(phone)
    if customer and customer.id is not None:
        job = JobRepository.get_active_by_customer(customer.id)
        if job:
            JobRepository.update_status(job.id, JobStatus.COMPLETED)  # type: ignore[arg-type]
            logger.info(
                "Job marcado como completado | job_id=%s | phone=%s | channel=%s",
                job.id, phone, channel,
            )
            return f"job_completed | job_id={job.id} | phone={phone}"

    # Intentar actualizar un lead
    lead = LeadRepository.get_contacted_by_phone(phone)
    if lead:
        LeadRepository.update_status(lead.id, LeadStatus.CONVERTED)  # type: ignore[arg-type]
        logger.info(
            "Lead marcado como convertido | lead_id=%s | phone=%s | channel=%s",
            lead.id, phone, channel,
        )
        return f"lead_converted | lead_id={lead.id} | phone={phone}"

    logger.debug("Respuesta entrante sin contexto activo | phone=%s", phone)
    return f"no_active_context | phone={phone}"
