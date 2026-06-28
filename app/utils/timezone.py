"""
Manejo de timezone para Texas (America/Chicago).

Texas opera en Central Time (CT):
  - CST: UTC-6  (noviembre → marzo)
  - CDT: UTC-5  (marzo → noviembre, horario de verano)

pytz maneja los cambios de DST automáticamente.
Toda la lógica del sistema almacena UTC en DB y convierte aquí al verificar.
"""

import logging
from datetime import datetime, timedelta, timezone

import pytz

from app.config import get_settings

logger = logging.getLogger(__name__)

_TEXAS_TZ = pytz.timezone("America/Chicago")


def get_texas_now() -> datetime:
    """Retorna el datetime actual en hora Texas (con tzinfo)."""
    return datetime.now(_TEXAS_TZ)


def to_texas_time(dt: datetime) -> datetime:
    """
    Convierte un datetime a hora Texas.
    Si dt no tiene tzinfo, se asume UTC.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_TEXAS_TZ)


def to_utc(dt_texas: datetime) -> datetime:
    """Convierte un datetime con timezone Texas a UTC."""
    if dt_texas.tzinfo is None:
        dt_texas = _TEXAS_TZ.localize(dt_texas)
    return dt_texas.astimezone(timezone.utc)


def is_within_send_window(dt_utc: datetime) -> bool:
    """
    Verifica si el momento dado está dentro de la ventana legal de envío.

    Texas Mini-TCPA (vigente Sep 2025):
      - Lunes a Sábado:  9:00 AM – 9:00 PM hora central
      - Domingo:        12:00 PM – 9:00 PM hora central

    Args:
        dt_utc: Momento a verificar, en UTC.

    Returns:
        True si se puede enviar, False si está fuera de ventana.
    """
    cfg = get_settings()
    dt_texas = to_texas_time(dt_utc)

    hour    = dt_texas.hour
    weekday = dt_texas.weekday()   # 0=Lunes … 5=Sábado … 6=Domingo

    end = cfg.send_window_end_hour  # 21

    start = (
        cfg.send_window_sunday_start_hour   # 12
        if weekday == 6
        else cfg.send_window_start_hour     # 9
    )

    in_window = start <= hour < end

    if not in_window:
        logger.debug(
            "Fuera de ventana | texas=%s | weekday=%d | window=%d-%d",
            dt_texas.strftime("%H:%M %Z"),
            weekday,
            start,
            end,
        )

    return in_window


def next_send_window_open(dt_utc: datetime) -> datetime:
    """
    Calcula cuándo abre la próxima ventana de envío.
    Útil para reagendar mensajes que llegan fuera de horario.
    Retorna datetime en UTC.
    """
    cfg = get_settings()
    dt_texas = to_texas_time(dt_utc)
    weekday  = dt_texas.weekday()

    # Intentar la ventana del mismo día
    start_today = (
        cfg.send_window_sunday_start_hour if weekday == 6 else cfg.send_window_start_hour
    )
    if dt_texas.hour < start_today:
        next_open = dt_texas.replace(hour=start_today, minute=0, second=0, microsecond=0)
        return to_utc(next_open)

    # Ya pasó la ventana de hoy → mañana
    tomorrow        = dt_texas + timedelta(days=1)
    next_weekday    = tomorrow.weekday()
    start_tomorrow  = (
        cfg.send_window_sunday_start_hour if next_weekday == 6 else cfg.send_window_start_hour
    )
    next_open = tomorrow.replace(hour=start_tomorrow, minute=0, second=0, microsecond=0)
    return to_utc(next_open)
