"""
Tests para app/utils/compliance.py — CRÍTICO (multas TCPA $500-$1,500/mensaje)

Cubre:
- is_stop_keyword: detección de opt-out por SMS
- can_send: blacklist, ventana horaria, límite de mensajes por job
- process_opt_out: registro inmediato en blacklist
"""

from datetime import datetime, timezone

import pytest

from app.utils.compliance import SendCheck, can_send, is_stop_keyword, process_opt_out
from app.models.blacklist import OptOutChannel


# Tiempo dentro de la ventana legal: martes 23 jun 2026, 2 PM CDT = 19:00 UTC
IN_WINDOW = datetime(2026, 6, 23, 19, 0, tzinfo=timezone.utc)

# Tiempo fuera de la ventana: lunes 22 jun 2026, 8 AM CDT = 13:00 UTC
OUT_OF_WINDOW = datetime(2026, 6, 22, 13, 0, tzinfo=timezone.utc)

PHONE = "+12145559001"


# ---------------------------------------------------------------------------
# is_stop_keyword
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("keyword", [
    "STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT",
])
def test_is_stop_keyword_reconoce_todos(keyword):
    assert is_stop_keyword(keyword) is True


@pytest.mark.parametrize("keyword", [
    "stop", "Stop", "STOP ", " stop", "  UNSUBSCRIBE  ",
])
def test_is_stop_keyword_case_insensitive_y_whitespace(keyword):
    assert is_stop_keyword(keyword) is True


@pytest.mark.parametrize("text", [
    "Hello",
    "please stop sending",  # contiene STOP pero no es solo STOP
    "YES",
    "",
    "STOPP",               # typo — no es keyword
])
def test_is_not_stop_keyword(text):
    assert is_stop_keyword(text) is False


# ---------------------------------------------------------------------------
# can_send — blacklist
# ---------------------------------------------------------------------------

def test_can_send_bloquea_numero_en_blacklist():
    from app.models.blacklist import BlacklistRepository

    BlacklistRepository.add(PHONE, OptOutChannel.SMS)

    result = can_send(PHONE, IN_WINDOW)

    assert result.allowed is False
    assert "blacklist" in result.reason.lower()


def test_can_send_permite_numero_limpio():
    # DB vacía → número no está en blacklist, tiempo dentro de ventana
    result = can_send(PHONE, IN_WINDOW)

    assert result.allowed is True
    assert result.reason == "OK"


# ---------------------------------------------------------------------------
# can_send — ventana horaria
# ---------------------------------------------------------------------------

def test_can_send_bloquea_fuera_de_ventana():
    # 8 AM CDT, antes de que abra la ventana
    result = can_send(PHONE, OUT_OF_WINDOW)

    assert result.allowed is False
    assert "horario" in result.reason.lower()


def test_can_send_domingo_antes_del_mediodia():
    # Domingo 21 jun, 11 AM CDT = 16:00 UTC — ventana dominical abre a las 12 PM
    domingo_11am = datetime(2026, 6, 21, 16, 0, tzinfo=timezone.utc)
    result = can_send(PHONE, domingo_11am)

    assert result.allowed is False


# ---------------------------------------------------------------------------
# can_send — límite de mensajes por job (TCPA max 2)
# ---------------------------------------------------------------------------

def test_can_send_bloquea_cuando_limite_alcanzado(job_at_message_limit):
    """Con 2 mensajes ya enviados, can_send debe bloquear el tercero."""
    result = can_send(PHONE, IN_WINDOW, job_id=job_at_message_limit.id)

    assert result.allowed is False
    assert "límite" in result.reason.lower()


def test_can_send_permite_primer_mensaje_del_job(sample_job):
    """Job nuevo sin mensajes → primer envío debe ser permitido."""
    result = can_send(PHONE, IN_WINDOW, job_id=sample_job.id)

    assert result.allowed is True


def test_can_send_sin_job_id_no_verifica_limite():
    """Sin job_id, no se aplica el límite de mensajes (flujo lead)."""
    result = can_send(PHONE, IN_WINDOW, job_id=None)

    assert result.allowed is True


# ---------------------------------------------------------------------------
# can_send — orden de verificaciones (blacklist siempre primero)
# ---------------------------------------------------------------------------

def test_blacklist_tiene_prioridad_sobre_ventana_horaria():
    """
    Si el número está en blacklist, se bloquea antes de verificar horario.
    El mensaje de error debe mencionar blacklist, no horario.
    """
    from app.models.blacklist import BlacklistRepository

    BlacklistRepository.add(PHONE, OptOutChannel.SMS)

    # Aunque el horario está fuera de ventana, la razón debe ser blacklist
    result = can_send(PHONE, OUT_OF_WINDOW)

    assert result.allowed is False
    assert "blacklist" in result.reason.lower()


# ---------------------------------------------------------------------------
# process_opt_out
# ---------------------------------------------------------------------------

def test_process_opt_out_agrega_a_blacklist():
    from app.models.blacklist import BlacklistRepository

    assert BlacklistRepository.is_blocked(PHONE) is False

    process_opt_out(PHONE, OptOutChannel.SMS)

    assert BlacklistRepository.is_blocked(PHONE) is True


def test_process_opt_out_bloquea_envios_futuros():
    process_opt_out(PHONE, OptOutChannel.WHATSAPP)

    result = can_send(PHONE, IN_WINDOW)

    assert result.allowed is False


# ---------------------------------------------------------------------------
# SendCheck — interfaz
# ---------------------------------------------------------------------------

def test_send_check_bool_true():
    check = SendCheck(allowed=True, reason="OK")
    assert bool(check) is True


def test_send_check_bool_false():
    check = SendCheck(allowed=False, reason="Bloqueado")
    assert bool(check) is False
