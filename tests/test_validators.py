"""
Tests para app/api/validators.py

Cubre:
- normalize_phone: múltiples formatos de entrada
- FacebookLeadPayload: resolución de nombre y normalización de teléfono
- CreateJobRequest: validación de campos
- UpdateJobRequest: validación de status
"""

import pytest
from pydantic import ValidationError

from app.api.validators import (
    CreateJobRequest,
    FacebookLeadPayload,
    UpdateJobRequest,
    normalize_phone,
)
from app.models.customer import Language


# ---------------------------------------------------------------------------
# normalize_phone — formatos válidos
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("+12145551234",   "+12145551234"),  # ya en E.164, sin cambio
    ("2145551234",     "+12145551234"),  # 10 dígitos → asume USA +1
    ("12145551234",    "+12145551234"),  # 11 dígitos con prefijo 1
    ("(214) 555-1234", "+12145551234"),  # formato clásico con paréntesis
    ("214-555-1234",   "+12145551234"),  # guiones
    ("214.555.1234",   "+12145551234"),  # puntos
    ("  2145551234  ", "+12145551234"),  # espacios al inicio y al final
])
def test_normalize_phone_valid(raw, expected):
    assert normalize_phone(raw) == expected


# ---------------------------------------------------------------------------
# normalize_phone — entradas inválidas
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [
    "12345",   # muy corto para E.164
    "abc",     # no es un número
    "",        # cadena vacía
])
def test_normalize_phone_invalid_raises(raw):
    with pytest.raises(ValueError, match="E.164"):
        normalize_phone(raw)


# ---------------------------------------------------------------------------
# FacebookLeadPayload — resolución de nombre
# ---------------------------------------------------------------------------

def test_facebook_lead_uses_full_name():
    payload = FacebookLeadPayload(phone="+12145551234", full_name="Juan Pérez")
    assert payload.get_name() == "Juan Pérez"


def test_facebook_lead_falls_back_to_name_field():
    payload = FacebookLeadPayload(phone="+12145551234", name="María López")
    assert payload.get_name() == "María López"


def test_facebook_lead_combines_first_and_last():
    payload = FacebookLeadPayload(
        phone="+12145551234",
        first_name="Carlos",
        last_name="García",
    )
    assert payload.get_name() == "Carlos García"


def test_facebook_lead_only_first_name():
    payload = FacebookLeadPayload(phone="+12145551234", first_name="Ana")
    assert payload.get_name() == "Ana"


def test_facebook_lead_no_name_defaults_to_cliente():
    payload = FacebookLeadPayload(phone="+12145551234")
    assert payload.get_name() == "Cliente"


def test_facebook_lead_whitespace_name_defaults_to_cliente():
    payload = FacebookLeadPayload(phone="+12145551234", full_name="   ")
    assert payload.get_name() == "Cliente"


def test_facebook_lead_phone_normalized():
    payload = FacebookLeadPayload(phone="2145551234", full_name="Test")
    assert payload.phone == "+12145551234"


def test_facebook_lead_default_language_is_spanish():
    payload = FacebookLeadPayload(phone="+12145551234")
    assert payload.language == Language.ES


def test_facebook_lead_explicit_language():
    payload = FacebookLeadPayload(phone="+12145551234", language=Language.EN)
    assert payload.language == Language.EN


def test_facebook_lead_invalid_phone_raises():
    with pytest.raises(ValidationError):
        FacebookLeadPayload(phone="123")


# ---------------------------------------------------------------------------
# CreateJobRequest
# ---------------------------------------------------------------------------

def test_create_job_valid():
    job = CreateJobRequest(
        phone="2145551234",
        name="Ana Torres",
        service="AC Repair",
        language=Language.EN,
    )
    assert job.phone == "+12145551234"
    assert job.name == "Ana Torres"
    assert job.service == "AC Repair"


def test_create_job_name_stripped():
    job = CreateJobRequest(
        phone="+12145551234",
        name="  Bob Smith  ",
        service="AC Install",
        language=Language.EN,
    )
    assert job.name == "Bob Smith"


def test_create_job_empty_name_raises():
    with pytest.raises(ValidationError):
        CreateJobRequest(
            phone="+12145551234",
            name="   ",
            service="AC Repair",
            language=Language.EN,
        )


def test_create_job_empty_service_raises():
    with pytest.raises(ValidationError):
        CreateJobRequest(
            phone="+12145551234",
            name="Test",
            service="",
            language=Language.EN,
        )


def test_create_job_invalid_phone_raises():
    with pytest.raises(ValidationError):
        CreateJobRequest(
            phone="123",
            name="Test",
            service="AC Install",
            language=Language.EN,
        )


def test_create_job_optional_notes():
    job = CreateJobRequest(
        phone="+12145551234",
        name="Test",
        service="AC Repair",
        language=Language.EN,
        notes="Checked condenser coil",
    )
    assert job.notes == "Checked condenser coil"


def test_create_job_notes_default_none():
    job = CreateJobRequest(
        phone="+12145551234",
        name="Test",
        service="AC Repair",
        language=Language.EN,
    )
    assert job.notes is None


# ---------------------------------------------------------------------------
# UpdateJobRequest
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", [
    "pending", "sent", "reminded", "completed", "opted_out",
])
def test_update_job_valid_status(status):
    req = UpdateJobRequest(status=status)
    assert req.status == status


def test_update_job_invalid_status_raises():
    with pytest.raises(ValidationError):
        UpdateJobRequest(status="desconocido")


def test_update_job_null_status_allowed():
    req = UpdateJobRequest(status=None, notes="Solo actualizo notas")
    assert req.status is None
    assert req.notes == "Solo actualizo notas"


def test_update_job_all_fields_none():
    req = UpdateJobRequest()
    assert req.status is None
    assert req.notes is None
