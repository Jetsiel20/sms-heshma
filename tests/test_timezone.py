"""
Tests para app/utils/timezone.py

Cubre las ventanas de envío TCPA Texas (Mini-TCPA, vigente Sep 2025):
  - Lunes–Sábado: 9 AM – 9 PM hora central (CDT/CST)
  - Domingo:     12 PM – 9 PM hora central

Conversión de referencia para junio 2026 (CDT = UTC-5):
  9 AM CDT  = 14:00 UTC
  12 PM CDT = 17:00 UTC
  9 PM CDT  = 02:00 UTC (día siguiente)

Fechas usadas:
  Domingo  21 jun 2026 = weekday 6
  Lunes    22 jun 2026 = weekday 0
  Martes   23 jun 2026 = weekday 1
  Sábado   27 jun 2026 = weekday 5
"""

from datetime import datetime, timezone

import pytest
import pytz

from app.utils.timezone import (
    is_within_send_window,
    next_send_window_open,
    to_texas_time,
    to_utc,
)


def utc(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# to_texas_time
# ---------------------------------------------------------------------------

def test_to_texas_time_naive_asume_utc():
    # Datetime sin tzinfo → se asume UTC
    naive = datetime(2026, 6, 22, 14, 0)  # 14:00 UTC = 9 AM CDT
    texas = to_texas_time(naive)
    assert texas.hour == 9


def test_to_texas_time_aware():
    aware = utc(2026, 6, 22, 14, 0)  # 14:00 UTC = 9 AM CDT
    texas = to_texas_time(aware)
    assert texas.hour == 9


def test_to_texas_time_preserva_fecha():
    # 1 AM UTC el lunes → domingo a las 8 PM CDT
    aware = utc(2026, 6, 22, 1, 0)
    texas = to_texas_time(aware)
    assert texas.weekday() == 6   # domingo
    assert texas.hour == 20


# ---------------------------------------------------------------------------
# to_utc
# ---------------------------------------------------------------------------

def test_to_utc_desde_texas():
    texas_tz = pytz.timezone("America/Chicago")
    texas_time = texas_tz.localize(datetime(2026, 6, 22, 9, 0))  # 9 AM CDT
    result = to_utc(texas_time)
    assert result.hour == 14  # 9 AM CDT = 14:00 UTC


# ---------------------------------------------------------------------------
# is_within_send_window — Lunes a Sábado (9 AM – 9 PM CDT)
# Lunes 22 jun 2026
# ---------------------------------------------------------------------------

def test_weekday_exactamente_9am_permitido():
    # 9:00 AM CDT = 14:00 UTC
    assert is_within_send_window(utc(2026, 6, 22, 14, 0)) is True


def test_weekday_8_59am_bloqueado():
    # 8:59 AM CDT = 13:59 UTC — un minuto antes de la apertura
    assert is_within_send_window(utc(2026, 6, 22, 13, 59)) is False


def test_weekday_8am_bloqueado():
    # 8:00 AM CDT = 13:00 UTC
    assert is_within_send_window(utc(2026, 6, 22, 13, 0)) is False


def test_weekday_mediodia_permitido():
    # 12:00 PM CDT = 17:00 UTC
    assert is_within_send_window(utc(2026, 6, 22, 17, 0)) is True


def test_weekday_8pm_permitido():
    # 8:00 PM CDT = 01:00 UTC (martes 23 jun)
    assert is_within_send_window(utc(2026, 6, 23, 1, 0)) is True


def test_weekday_20_59_permitido():
    # 8:59 PM CDT = 01:59 UTC — último minuto de la ventana
    assert is_within_send_window(utc(2026, 6, 23, 1, 59)) is True


def test_weekday_exactamente_9pm_bloqueado():
    # 9:00 PM CDT = 02:00 UTC — el límite NO está incluido (hour < 21)
    assert is_within_send_window(utc(2026, 6, 23, 2, 0)) is False


def test_weekday_10pm_bloqueado():
    # 10:00 PM CDT = 03:00 UTC
    assert is_within_send_window(utc(2026, 6, 23, 3, 0)) is False


# ---------------------------------------------------------------------------
# is_within_send_window — Domingo (12 PM – 9 PM CDT)
# Domingo 21 jun 2026
# ---------------------------------------------------------------------------

def test_domingo_exactamente_mediodia_permitido():
    # 12:00 PM CDT = 17:00 UTC
    assert is_within_send_window(utc(2026, 6, 21, 17, 0)) is True


def test_domingo_11am_bloqueado():
    # 11:00 AM CDT = 16:00 UTC — antes de la apertura dominical
    assert is_within_send_window(utc(2026, 6, 21, 16, 0)) is False


def test_domingo_9am_bloqueado_aunque_seria_ok_en_semana():
    # 9 AM CDT = 14:00 UTC — en semana estaría OK, domingo NO
    assert is_within_send_window(utc(2026, 6, 21, 14, 0)) is False


def test_domingo_8pm_permitido():
    # 8:00 PM CDT = 01:00 UTC (lunes 22 jun)
    assert is_within_send_window(utc(2026, 6, 22, 1, 0)) is True


def test_domingo_exactamente_9pm_bloqueado():
    # 9:00 PM CDT = 02:00 UTC (lunes 22 jun)
    assert is_within_send_window(utc(2026, 6, 22, 2, 0)) is False


# ---------------------------------------------------------------------------
# next_send_window_open — reagendamiento automático
# ---------------------------------------------------------------------------

def test_next_window_antes_de_apertura_hoy():
    # Lunes 22 jun, 7 AM CDT (12:00 UTC) → abre mismo día a las 9 AM CDT (14:00 UTC)
    now = utc(2026, 6, 22, 12, 0)
    next_open = next_send_window_open(now)
    texas = to_texas_time(next_open)
    assert texas.weekday() == 0   # lunes
    assert texas.hour == 9
    assert texas.minute == 0


def test_next_window_despues_del_cierre_hoy():
    # Lunes 22 jun, 10 PM CDT (03:00 UTC martes) → abre martes 9 AM CDT (14:00 UTC)
    now = utc(2026, 6, 23, 3, 0)
    next_open = next_send_window_open(now)
    texas = to_texas_time(next_open)
    assert texas.weekday() == 1   # martes
    assert texas.hour == 9


def test_next_window_domingo_antes_del_mediodia():
    # Domingo 21 jun, 10 AM CDT (15:00 UTC) → abre mismo día a las 12 PM CDT (17:00 UTC)
    now = utc(2026, 6, 21, 15, 0)
    next_open = next_send_window_open(now)
    texas = to_texas_time(next_open)
    assert texas.weekday() == 6   # domingo
    assert texas.hour == 12


def test_next_window_sabado_noche_da_domingo_mediodia():
    # Sábado 27 jun, 10 PM CDT (03:00 UTC domingo 28) → abre domingo a las 12 PM
    now = utc(2026, 6, 28, 3, 0)
    next_open = next_send_window_open(now)
    texas = to_texas_time(next_open)
    assert texas.weekday() == 6   # domingo
    assert texas.hour == 12
