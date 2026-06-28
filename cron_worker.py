#!/usr/bin/env python3
"""
cron_worker.py — Motor de envío programado de Heshma SMS Automation.

Ejecutar cada 5 minutos via PythonAnywhere Scheduled Tasks:
    /home/heyser/.virtualenvs/sms-heshma/bin/python /home/heyser/sms-heshma/cron_worker.py

Procesa en orden:
  1. Leads pendientes    → SMS/WhatsApp de seguimiento inmediato (< 2 min)
  2. Jobs pendientes     → SMS/WhatsApp de solicitud de reseña (45 min post-trabajo)
  3. Recordatorios       → SMS/WhatsApp si no hubo respuesta (24h)
  4. Confirmaciones STOP → SMS único de confirmación de baja (TCPA obligatorio)

No depende de Flask. Corre como proceso independiente via cron.
Tiempo de ejecución esperado: < 10 segundos para volúmenes normales (1-20 jobs).
"""

import logging
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Path setup — DEBE ir antes de cualquier import de app.*
# os.chdir() garantiza que pydantic-settings encuentre el .env
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_ROOT)
sys.path.insert(0, PROJECT_ROOT)

from app.config import get_settings
from app.database import close_connection, init_db
from app.models.blacklist import BlacklistRepository
from app.models.customer import CustomerRepository, Language
from app.models.job import JobRepository, JobStatus
from app.models.lead import LeadRepository, LeadStatus
from app.models.message import MessageStatus, MessageType
from app.services.sms_service import send_sms
from app.services.whatsapp_service import send_whatsapp_with_sms_fallback
from app.utils.compliance import can_send
from app.utils.templates import (
    lead_followup_en,
    lead_followup_es,
    optout_confirm_en,
    reminder_en,
    reminder_es,
    review_request_en,
    review_request_es,
)
from app.utils.timezone import is_within_send_window

logger = logging.getLogger("cron_worker")


def _configure_logging() -> None:
    cfg = get_settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


# ---------------------------------------------------------------------------
# Flujo 1: Leads de Facebook Ads (envío inmediato, < 2 minutos)
# ---------------------------------------------------------------------------

def process_leads(now_utc: datetime) -> None:
    """Contacta leads de Facebook con un SMS/WhatsApp de seguimiento inmediato."""
    leads = LeadRepository.get_pending_sends(now_utc)
    if not leads:
        logger.debug("Sin leads pendientes")
        return

    logger.info("Leads pendientes: %d", len(leads))

    for lead in leads:
        try:
            check = can_send(lead.phone, now_utc)

            if not check.allowed:
                if BlacklistRepository.is_blocked(lead.phone):
                    # Número en blacklist permanente — cerrar el lead
                    LeadRepository.update_status(lead.id, LeadStatus.OPTED_OUT)
                    logger.warning(
                        "Lead cerrado por blacklist | id=%d | phone=%s",
                        lead.id, lead.phone,
                    )
                else:
                    # Fuera de ventana horaria — se reintentará en 5 minutos
                    logger.info(
                        "Lead pospuesto por ventana horaria | id=%d | razón: %s",
                        lead.id, check.reason,
                    )
                continue

            if lead.language == Language.ES:
                result = send_whatsapp_with_sms_fallback(
                    to_phone=lead.phone,
                    body_whatsapp=lead_followup_es(lead.name, lead.service_interest),
                    body_sms=lead_followup_en(lead.name, lead.service_interest),
                    message_type=MessageType.LEAD_FOLLOWUP,
                    lead_id=lead.id,
                )
            else:
                result = send_sms(
                    to_phone=lead.phone,
                    body=lead_followup_en(lead.name, lead.service_interest),
                    message_type=MessageType.LEAD_FOLLOWUP,
                    lead_id=lead.id,
                )

            if result.status == MessageStatus.SENT:
                LeadRepository.update_status(lead.id, LeadStatus.CONTACTED)
                logger.info(
                    "Lead contactado | id=%d | phone=%s | canal=%s",
                    lead.id, lead.phone, result.channel,
                )
            else:
                logger.error(
                    "Lead no enviado | id=%d | status=%s | error=%s",
                    lead.id, result.status, result.error_message,
                )

        except Exception:
            logger.exception("Error procesando lead | id=%d", lead.id)


# ---------------------------------------------------------------------------
# Flujo 2a: Solicitud de reseña (primer mensaje, ~45 min post-trabajo)
# ---------------------------------------------------------------------------

def process_review_requests(now_utc: datetime) -> None:
    """Envía solicitud de reseña a jobs con scheduled_at <= ahora y status=pending."""
    cfg  = get_settings()
    jobs = JobRepository.get_pending_review_sends(now_utc)
    if not jobs:
        logger.debug("Sin jobs pendientes de reseña")
        return

    logger.info("Jobs pendientes de reseña: %d", len(jobs))

    for job in jobs:
        try:
            customer = CustomerRepository.get_by_id(job.customer_id)
            if not customer:
                logger.error(
                    "Customer no encontrado | job_id=%d | customer_id=%d",
                    job.id, job.customer_id,
                )
                continue

            check = can_send(customer.phone, now_utc, job_id=job.id)

            if not check.allowed:
                if BlacklistRepository.is_blocked(customer.phone):
                    JobRepository.update_status(job.id, JobStatus.OPTED_OUT)
                    logger.warning(
                        "Job cerrado por blacklist | id=%d | phone=%s",
                        job.id, customer.phone,
                    )
                else:
                    logger.info(
                        "Job pospuesto | id=%d | razón: %s",
                        job.id, check.reason,
                    )
                continue

            if customer.language == Language.ES:
                result = send_whatsapp_with_sms_fallback(
                    to_phone=customer.phone,
                    body_whatsapp=review_request_es(customer.name, job.service),
                    body_sms=review_request_en(customer.name, job.service),
                    message_type=MessageType.REVIEW_REQUEST,
                    job_id=job.id,
                )
            else:
                result = send_sms(
                    to_phone=customer.phone,
                    body=review_request_en(customer.name, job.service),
                    message_type=MessageType.REVIEW_REQUEST,
                    job_id=job.id,
                )

            if result.status == MessageStatus.SENT:
                reminder_at = now_utc + timedelta(hours=cfg.reminder_delay_hours)
                JobRepository.update_status(job.id, JobStatus.SENT, reminder_at=reminder_at)
                logger.info(
                    "Reseña solicitada | job_id=%d | phone=%s | recordatorio=%s UTC",
                    job.id, customer.phone, reminder_at.strftime("%Y-%m-%d %H:%M"),
                )
            else:
                logger.error(
                    "Reseña no enviada | job_id=%d | status=%s | error=%s",
                    job.id, result.status, result.error_message,
                )

        except Exception:
            logger.exception("Error procesando solicitud de reseña | job_id=%d", job.id)


# ---------------------------------------------------------------------------
# Flujo 2b: Recordatorio (24h después si no hubo respuesta)
# ---------------------------------------------------------------------------

def process_reminders(now_utc: datetime) -> None:
    """Envía recordatorio a jobs en status=sent con reminder_at <= ahora."""
    jobs = JobRepository.get_pending_reminders(now_utc)
    if not jobs:
        logger.debug("Sin recordatorios pendientes")
        return

    logger.info("Recordatorios pendientes: %d", len(jobs))

    for job in jobs:
        try:
            customer = CustomerRepository.get_by_id(job.customer_id)
            if not customer:
                logger.error(
                    "Customer no encontrado | job_id=%d | customer_id=%d",
                    job.id, job.customer_id,
                )
                continue

            check = can_send(customer.phone, now_utc, job_id=job.id)

            if not check.allowed:
                if BlacklistRepository.is_blocked(customer.phone):
                    JobRepository.update_status(job.id, JobStatus.OPTED_OUT)
                    logger.warning(
                        "Recordatorio bloqueado por blacklist | job_id=%d | phone=%s",
                        job.id, customer.phone,
                    )
                else:
                    # Puede ser ventana horaria O límite de mensajes ya alcanzado
                    logger.info(
                        "Recordatorio bloqueado/pospuesto | job_id=%d | razón: %s",
                        job.id, check.reason,
                    )
                continue

            if customer.language == Language.ES:
                result = send_whatsapp_with_sms_fallback(
                    to_phone=customer.phone,
                    body_whatsapp=reminder_es(customer.name, job.service),
                    body_sms=reminder_en(customer.name, job.service),
                    message_type=MessageType.REMINDER,
                    job_id=job.id,
                )
            else:
                result = send_sms(
                    to_phone=customer.phone,
                    body=reminder_en(customer.name, job.service),
                    message_type=MessageType.REMINDER,
                    job_id=job.id,
                )

            if result.status == MessageStatus.SENT:
                JobRepository.update_status(job.id, JobStatus.REMINDED)
                logger.info(
                    "Recordatorio enviado | job_id=%d | phone=%s",
                    job.id, customer.phone,
                )
            else:
                logger.error(
                    "Recordatorio no enviado | job_id=%d | status=%s | error=%s",
                    job.id, result.status, result.error_message,
                )

        except Exception:
            logger.exception("Error procesando recordatorio | job_id=%d", job.id)


# ---------------------------------------------------------------------------
# TCPA: Confirmación de baja — único SMS permitido a números en blacklist
# ---------------------------------------------------------------------------

def process_optout_confirmations(now_utc: datetime) -> None:
    """
    Envía el SMS de confirmación de baja (TCPA obligatorio).

    NOTA: Se omite can_send() intencionalmente — el número YA está en blacklist,
    pero la regulación TCPA permite exactamente 1 SMS de confirmación post-STOP.
    Solo verifica la ventana horaria directamente.
    """
    if not is_within_send_window(now_utc):
        return

    pending = BlacklistRepository.list_pending_confirmations()
    if not pending:
        return

    logger.info("Confirmaciones de baja pendientes: %d", len(pending))

    for entry in pending:
        try:
            # Idioma desconocido para números en blacklist → inglés por defecto
            # SMS (no WhatsApp) para máxima confiabilidad de entrega
            result = send_sms(
                to_phone=entry.phone,
                body=optout_confirm_en(),
                message_type=MessageType.OPTOUT_CONFIRM,
            )

            if result.status == MessageStatus.SENT:
                BlacklistRepository.mark_confirmation_sent(entry.phone)
                logger.info("Confirmación de baja enviada | phone=%s", entry.phone)
            else:
                logger.error(
                    "Confirmación de baja fallida | phone=%s | error=%s",
                    entry.phone, result.error_message,
                )

        except Exception:
            logger.exception("Error enviando confirmación de baja | phone=%s", entry.phone)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _write_heartbeat() -> None:
    """Escribe el timestamp actual al archivo .cron_heartbeat para monitoreo del dashboard."""
    path = pathlib.Path(PROJECT_ROOT) / ".cron_heartbeat"
    path.write_text(datetime.now(timezone.utc).isoformat())


def main() -> None:
    _configure_logging()
    init_db()

    now_utc = datetime.now(timezone.utc)
    logger.info(
        "=== Cron worker iniciado | %s UTC ===",
        now_utc.strftime("%Y-%m-%d %H:%M:%S"),
    )

    try:
        process_leads(now_utc)
        process_review_requests(now_utc)
        process_reminders(now_utc)
        process_optout_confirmations(now_utc)
    finally:
        close_connection()

    # Heartbeat al final — solo si el procesamiento completó sin error fatal
    _write_heartbeat()
    logger.info("=== Cron worker completado ===")


if __name__ == "__main__":
    main()
