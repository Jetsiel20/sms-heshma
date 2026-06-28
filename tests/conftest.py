"""
Fixtures compartidas para todos los tests.

Cada test recibe automáticamente:
- Variables de entorno mock (sin credenciales Twilio reales)
- Base de datos SQLite fresca en directorio temporal (aislamiento total)
"""

import pytest

from app.config import get_settings
from app.database import close_connection, init_db


_TEST_ENV = {
    "TWILIO_ACCOUNT_SID": "ACtest00000000000000000000000000000",
    "TWILIO_AUTH_TOKEN": "test_auth_token_00000000000000000",
    "TWILIO_SMS_NUMBER": "+12145550000",
    "TWILIO_WHATSAPP_NUMBER": "whatsapp:+12145550001",
    "SECRET_KEY": "test-secret-key-not-real-xxxxxxxx",
    "GOOGLE_REVIEW_LINK": "https://g.page/r/test",
    "FLASK_ENV": "testing",
    "LOG_LEVEL": "WARNING",
}


@pytest.fixture(autouse=True)
def test_env(monkeypatch, tmp_path):
    """
    Configura entorno de prueba aislado para cada test.

    - Env vars mock (no se usan credenciales reales de Twilio)
    - DB SQLite en tmp_path: cada test parte de una DB vacía
    - Limpia el cache de Settings antes y después del test
    """
    for key, val in _TEST_ENV.items():
        monkeypatch.setenv(key, val)

    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    get_settings.cache_clear()
    close_connection()
    init_db()

    yield

    close_connection()
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Helpers para crear registros en DB dentro de los tests
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_customer():
    """Retorna un Customer guardado en DB."""
    from app.models.customer import Customer, CustomerRepository, Language

    return CustomerRepository.upsert(Customer(
        phone="+12145559001",
        name="Test Customer",
        language=Language.EN,
    ))


@pytest.fixture
def sample_job(sample_customer):
    """Retorna un Job guardado en DB, asociado a sample_customer."""
    from datetime import datetime, timezone

    from app.models.job import Job, JobRepository

    return JobRepository.create(Job(
        customer_id=sample_customer.id,
        service="AC Repair Test",
        scheduled_at=datetime.now(timezone.utc),
    ))


@pytest.fixture
def job_at_message_limit(sample_job):
    """
    Retorna un Job que ya tiene 2 mensajes enviados (límite TCPA alcanzado).
    El cron_worker no debe enviar más mensajes para este job.
    """
    from datetime import datetime, timezone

    from app.models.message import (
        Message,
        MessageChannel,
        MessageRepository,
        MessageStatus,
        MessageType,
    )

    for _ in range(2):
        MessageRepository.create(Message(
            to_phone=sample_job.customer_id and "+12145559001",
            channel=MessageChannel.SMS,
            message_type=MessageType.REVIEW_REQUEST,
            body="Test review request",
            status=MessageStatus.SENT,
            job_id=sample_job.id,
            sent_at=datetime.now(timezone.utc),
        ))

    return sample_job
