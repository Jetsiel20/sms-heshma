"""
Compliance TCPA Texas — única fuente de verdad para reglas de envío.

Toda verificación antes de enviar un SMS/WhatsApp DEBE pasar por can_send().
Si la ley cambia, se actualiza este archivo y solo este archivo.

Texas Mini-TCPA vigente desde Sep 1, 2025.
FCC opt-out rules vigentes desde Abr 11, 2025.
Multas: $500–$1,500 por mensaje fuera de norma.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from app.config import get_settings
from app.models.blacklist import BlacklistRepository, OptOutChannel
from app.models.message import MessageRepository
from app.utils.timezone import is_within_send_window, to_texas_time

logger = logging.getLogger(__name__)

# Palabras clave de opt-out reconocidas por TCPA + CTIA
# FCC rules (Abr 2025): aceptar opt-out por "cualquier medio razonable"
# Estos keywords siguen siendo el canal primario de opt-out por SMS
STOP_KEYWORDS: frozenset[str] = frozenset({
    "STOP",
    "STOPALL",
    "UNSUBSCRIBE",
    "CANCEL",
    "END",
    "QUIT",
})


@dataclass(frozen=True)
class SendCheck:
    """Resultado de la verificación de compliance. Inmutable."""
    allowed: bool
    reason: str

    def __bool__(self) -> bool:
        return self.allowed


def is_stop_keyword(body: str) -> bool:
    """Retorna True si el mensaje es una palabra clave de opt-out TCPA."""
    return body.strip().upper() in STOP_KEYWORDS


def can_send(
    phone: str,
    now_utc: datetime,
    job_id: int | None = None,
) -> SendCheck:
    """
    Punto de entrada único para verificar si se puede enviar un mensaje.

    Verifica en orden:
      1. Blacklist STOP — bloqueo permanente e inmediato
      2. Ventana horaria Texas — horario legal TCPA
      3. Límite de mensajes por job — máximo 2 (TCPA)

    Args:
        phone:   Número destino en formato E.164.
        now_utc: Momento actual en UTC (inyectado para testabilidad).
        job_id:  Si se provee, verifica el límite de mensajes del job.

    Returns:
        SendCheck con allowed=True si se puede enviar, False con la razón.
    """
    # ------------------------------------------------------------------
    # 1. Blacklist — verificación crítica, siempre primero
    # ------------------------------------------------------------------
    if BlacklistRepository.is_blocked(phone):
        logger.warning("Envío bloqueado | blacklist | phone=%s", phone)
        return SendCheck(False, f"Número en blacklist permanente: {phone}")

    # ------------------------------------------------------------------
    # 2. Ventana horaria Texas
    # ------------------------------------------------------------------
    if not is_within_send_window(now_utc):
        dt_texas = to_texas_time(now_utc)
        reason = (
            f"Fuera de horario permitido Texas: "
            f"{dt_texas.strftime('%A %H:%M %Z')}. "
            f"Permitido: L-S 9AM-9PM, Dom 12PM-9PM"
        )
        logger.info("Envío pospuesto | ventana horaria | phone=%s | hora=%s", phone, dt_texas.strftime("%H:%M"))
        return SendCheck(False, reason)

    # ------------------------------------------------------------------
    # 3. Límite de mensajes por job (solo aplica a flujo de reseñas)
    # ------------------------------------------------------------------
    if job_id is not None:
        cfg      = get_settings()
        sent     = MessageRepository.count_sent_for_job(job_id)
        max_msgs = cfg.max_messages_per_job

        if sent >= max_msgs:
            reason = f"Límite TCPA alcanzado para job {job_id}: {sent}/{max_msgs} mensajes"
            logger.warning("Envío bloqueado | límite mensajes | job_id=%s | sent=%d", job_id, sent)
            return SendCheck(False, reason)

    return SendCheck(True, "OK")


def process_opt_out(phone: str, channel: OptOutChannel) -> None:
    """
    Registra un opt-out en la blacklist de forma inmediata.
    La confirmación de baja se envía por el cron_worker posteriormente.

    Llamar esto tan pronto como se detecte un STOP, sin demora.
    """
    BlacklistRepository.add(phone, channel)
    logger.warning(
        "OPT-OUT procesado | phone=%s | channel=%s | ACCIÓN INMEDIATA",
        phone,
        channel,
    )
