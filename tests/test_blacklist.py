"""
Tests para app/models/blacklist.py — BlacklistRepository

La blacklist es la defensa más crítica del sistema: un número que envió STOP
NUNCA debe recibir más mensajes. TCPA Texas multa $500-$1,500 por mensaje.
"""

import pytest

from app.models.blacklist import BlacklistEntry, BlacklistRepository, OptOutChannel


PHONE_A = "+12145559100"
PHONE_B = "+12145559101"


# ---------------------------------------------------------------------------
# is_blocked
# ---------------------------------------------------------------------------

def test_numero_desconocido_no_esta_bloqueado():
    assert BlacklistRepository.is_blocked(PHONE_A) is False


def test_numero_agregado_queda_bloqueado():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    assert BlacklistRepository.is_blocked(PHONE_A) is True


def test_bloqueo_no_afecta_otros_numeros():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    assert BlacklistRepository.is_blocked(PHONE_B) is False


# ---------------------------------------------------------------------------
# add — upsert behavior
# ---------------------------------------------------------------------------

def test_add_retorna_blacklist_entry():
    entry = BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    assert isinstance(entry, BlacklistEntry)
    assert entry.phone == PHONE_A
    assert entry.opt_out_channel == OptOutChannel.SMS
    assert entry.id is not None


def test_add_upsert_actualiza_canal():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    updated = BlacklistRepository.add(PHONE_A, OptOutChannel.WHATSAPP)

    assert updated.opt_out_channel == OptOutChannel.WHATSAPP
    # Solo debe existir un registro (no duplicado)
    entry = BlacklistRepository.get_by_phone(PHONE_A)
    assert entry is not None
    assert entry.opt_out_channel == OptOutChannel.WHATSAPP


def test_add_upsert_reinicia_confirmation_sent():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    BlacklistRepository.mark_confirmation_sent(PHONE_A)

    # Vuelve a agregar → confirmation_sent debe volver a False
    updated = BlacklistRepository.add(PHONE_A, OptOutChannel.PHONE)
    assert updated.confirmation_sent is False


# ---------------------------------------------------------------------------
# get_by_phone
# ---------------------------------------------------------------------------

def test_get_by_phone_retorna_entry():
    BlacklistRepository.add(PHONE_A, OptOutChannel.WEB)
    entry = BlacklistRepository.get_by_phone(PHONE_A)

    assert entry is not None
    assert entry.phone == PHONE_A
    assert entry.opt_out_channel == OptOutChannel.WEB
    assert entry.opt_out_at is not None


def test_get_by_phone_retorna_none_para_desconocido():
    assert BlacklistRepository.get_by_phone(PHONE_A) is None


# ---------------------------------------------------------------------------
# mark_confirmation_sent
# ---------------------------------------------------------------------------

def test_mark_confirmation_sent():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    entry = BlacklistRepository.get_by_phone(PHONE_A)
    assert entry.confirmation_sent is False

    BlacklistRepository.mark_confirmation_sent(PHONE_A)

    entry = BlacklistRepository.get_by_phone(PHONE_A)
    assert entry.confirmation_sent is True


# ---------------------------------------------------------------------------
# list_pending_confirmations
# ---------------------------------------------------------------------------

def test_list_pending_confirmations_vacia_al_inicio():
    assert BlacklistRepository.list_pending_confirmations() == []


def test_list_pending_confirmations_incluye_nuevos_opt_outs():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    BlacklistRepository.add(PHONE_B, OptOutChannel.WHATSAPP)

    pendientes = BlacklistRepository.list_pending_confirmations()

    assert len(pendientes) == 2
    phones = {e.phone for e in pendientes}
    assert phones == {PHONE_A, PHONE_B}


def test_list_pending_confirmations_excluye_ya_confirmados():
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)
    BlacklistRepository.add(PHONE_B, OptOutChannel.SMS)
    BlacklistRepository.mark_confirmation_sent(PHONE_A)

    pendientes = BlacklistRepository.list_pending_confirmations()

    assert len(pendientes) == 1
    assert pendientes[0].phone == PHONE_B


# ---------------------------------------------------------------------------
# Canales de opt-out
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("channel", list(OptOutChannel))
def test_todos_los_canales_son_aceptados(channel):
    entry = BlacklistRepository.add(PHONE_A, channel)
    assert entry.opt_out_channel == channel
    # Limpiar para la siguiente iteración del parametrize
    BlacklistRepository.add(PHONE_A, OptOutChannel.SMS)  # upsert, no duplica
