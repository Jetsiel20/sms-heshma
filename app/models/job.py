"""
Modelo Job y su repositorio de base de datos.

Job representa un trabajo HVAC completado por Heyser.
El cron_worker consulta jobs con status='pending' y scheduled_at <= ahora.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.database import get_connection

logger = logging.getLogger(__name__)


class JobStatus(StrEnum):
    PENDING   = "pending"    # esperando enviar el SMS de reseña
    SENT      = "sent"       # primer SMS enviado, esperando respuesta
    REMINDED  = "reminded"   # recordatorio enviado (máximo 1)
    COMPLETED = "completed"  # cliente dejó reseña o interactuó
    OPTED_OUT = "opted_out"  # cliente envió STOP
    CANCELLED = "cancelled"  # Heyser canceló el SMS manualmente


@dataclass
class Job:
    """Representación en memoria de un trabajo completado."""

    customer_id: int
    service: str
    scheduled_at: datetime       # UTC: cuándo enviar el SMS de reseña
    status: JobStatus = JobStatus.PENDING
    reminder_at: datetime | None = None   # UTC: cuándo enviar recordatorio
    notes: str | None = None
    id: int | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.service.strip():
            raise ValueError("service no puede estar vacío")


class JobRepository:
    """Acceso a datos para Job. Sin lógica de negocio."""

    @staticmethod
    def create(job: Job) -> Job:
        """Inserta un nuevo job. Retorna el Job con el id asignado."""
        conn = get_connection()
        cursor = conn.execute(
            """
            INSERT INTO jobs (customer_id, service, scheduled_at, status, notes)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                job.customer_id,
                job.service,
                job.scheduled_at.isoformat(),
                str(job.status),
                job.notes,
            ),
        )
        conn.commit()
        job_id = cursor.lastrowid
        logger.debug("Job creado | id=%s | customer_id=%s", job_id, job.customer_id)
        return JobRepository.get_by_id(job_id)  # type: ignore[return-value]

    @staticmethod
    def get_by_id(job_id: int) -> Job | None:
        row = get_connection().execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        return _row_to_job(row) if row else None

    @staticmethod
    def get_pending_review_sends(now_utc: datetime) -> list[Job]:
        """
        Jobs listos para enviar el SMS inicial de reseña.
        Condición: status=pending Y scheduled_at <= ahora (UTC).
        """
        rows = get_connection().execute(
            """
            SELECT * FROM jobs
            WHERE status = 'pending'
              AND scheduled_at <= ?
            ORDER BY scheduled_at ASC
            """,
            (now_utc.isoformat(),),
        ).fetchall()
        return [_row_to_job(r) for r in rows]

    @staticmethod
    def get_pending_reminders(now_utc: datetime) -> list[Job]:
        """
        Jobs listos para enviar el recordatorio.
        Condición: status=sent Y reminder_at <= ahora (UTC) Y reminder_at IS NOT NULL.
        """
        rows = get_connection().execute(
            """
            SELECT * FROM jobs
            WHERE status = 'sent'
              AND reminder_at IS NOT NULL
              AND reminder_at <= ?
            ORDER BY reminder_at ASC
            """,
            (now_utc.isoformat(),),
        ).fetchall()
        return [_row_to_job(r) for r in rows]

    @staticmethod
    def update_status(
        job_id: int,
        status: JobStatus,
        reminder_at: datetime | None = None,
    ) -> None:
        """Actualiza status y opcionalmente reminder_at de un job."""
        conn = get_connection()
        conn.execute(
            """
            UPDATE jobs
            SET status      = ?,
                reminder_at = ?
            WHERE id = ?
            """,
            (str(status), reminder_at.isoformat() if reminder_at else None, job_id),
        )
        conn.commit()
        logger.debug("Job actualizado | id=%s | status=%s", job_id, status)

    @staticmethod
    def get_active_by_customer(customer_id: int) -> "Job | None":
        """
        Retorna el job más reciente en status=sent o reminded para un customer.
        Usado por review_tracker para marcar engagement cuando el cliente responde.
        """
        row = get_connection().execute(
            """
            SELECT * FROM jobs
            WHERE customer_id = ?
              AND status IN ('sent', 'reminded')
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (customer_id,),
        ).fetchone()
        return _row_to_job(row) if row else None

    @staticmethod
    def list_all(limit: int = 100) -> list[Job]:
        """Retorna los jobs más recientes."""
        rows = get_connection().execute(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_job(r) for r in rows]


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=row["id"],
        customer_id=row["customer_id"],
        service=row["service"],
        scheduled_at=datetime.fromisoformat(row["scheduled_at"]),
        reminder_at=datetime.fromisoformat(row["reminder_at"]) if row["reminder_at"] else None,
        status=JobStatus(row["status"]),
        notes=row["notes"],
        completed_at=datetime.fromisoformat(row["completed_at"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )
