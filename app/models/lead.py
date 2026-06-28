"""
Modelo Lead y su repositorio de base de datos.

Lead representa un prospecto de Facebook Ads (pre-cliente).
El cron_worker consulta leads con status='pending' y scheduled_at <= ahora.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.database import get_connection
from app.models.customer import Language

logger = logging.getLogger(__name__)


class LeadStatus(StrEnum):
    PENDING   = "pending"    # SMS inmediato aún no enviado
    CONTACTED = "contacted"  # SMS enviado, esperando respuesta
    CONVERTED = "converted"  # Se convirtió en trabajo (job)
    OPTED_OUT = "opted_out"  # Envió STOP
    DUPLICATE = "duplicate"  # zapier_lead_id ya existía en DB


class LeadSource(StrEnum):
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    WEBSITE  = "website"
    MANUAL   = "manual"


@dataclass
class Lead:
    """Representación en memoria de un lead de Facebook Ads."""

    phone: str
    name: str
    language: Language
    scheduled_at: datetime         # UTC: para leads = momento de llegada (envío inmediato)
    service_interest: str | None = None
    source: LeadSource = LeadSource.FACEBOOK
    status: LeadStatus = LeadStatus.PENDING
    zapier_lead_id: str | None = None   # ID único de Facebook para deduplicación
    id: int | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.phone.startswith("+"):
            raise ValueError(f"Phone debe estar en formato E.164: {self.phone!r}")
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")


class LeadRepository:
    """Acceso a datos para Lead. Sin lógica de negocio."""

    @staticmethod
    def create(lead: Lead) -> Lead | None:
        """
        Inserta un nuevo lead.
        Si zapier_lead_id ya existe, retorna None (duplicado detectado).
        """
        conn = get_connection()
        try:
            cursor = conn.execute(
                """
                INSERT INTO leads
                    (phone, name, language, service_interest, source,
                     scheduled_at, status, zapier_lead_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lead.phone,
                    lead.name,
                    str(lead.language),
                    lead.service_interest,
                    str(lead.source),
                    lead.scheduled_at.isoformat(),
                    str(lead.status),
                    lead.zapier_lead_id,
                ),
            )
            conn.commit()
            lead_id = cursor.lastrowid
            logger.debug("Lead creado | id=%s | phone=%s", lead_id, lead.phone)
            return LeadRepository.get_by_id(lead_id)  # type: ignore[return-value]
        except Exception as exc:
            # UNIQUE constraint en zapier_lead_id → duplicado
            if "UNIQUE constraint" in str(exc):
                logger.warning("Lead duplicado detectado | zapier_lead_id=%s", lead.zapier_lead_id)
                return None
            raise

    @staticmethod
    def get_by_id(lead_id: int) -> Lead | None:
        row = get_connection().execute(
            "SELECT * FROM leads WHERE id = ?", (lead_id,)
        ).fetchone()
        return _row_to_lead(row) if row else None

    @staticmethod
    def get_pending_sends(now_utc: datetime) -> list[Lead]:
        """
        Leads listos para enviar el SMS inmediato.
        Condición: status=pending Y scheduled_at <= ahora (UTC).
        """
        rows = get_connection().execute(
            """
            SELECT * FROM leads
            WHERE status = 'pending'
              AND scheduled_at <= ?
            ORDER BY scheduled_at ASC
            """,
            (now_utc.isoformat(),),
        ).fetchall()
        return [_row_to_lead(r) for r in rows]

    @staticmethod
    def update_status(lead_id: int, status: LeadStatus) -> None:
        conn = get_connection()
        conn.execute(
            "UPDATE leads SET status = ? WHERE id = ?",
            (str(status), lead_id),
        )
        conn.commit()
        logger.debug("Lead actualizado | id=%s | status=%s", lead_id, status)

    @staticmethod
    def get_contacted_by_phone(phone: str) -> "Lead | None":
        """
        Retorna el lead más reciente en status=contacted para un teléfono.
        Usado por review_tracker para marcar conversión cuando el lead responde.
        """
        row = get_connection().execute(
            """
            SELECT * FROM leads
            WHERE phone = ?
              AND status = 'contacted'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (phone,),
        ).fetchone()
        return _row_to_lead(row) if row else None

    @staticmethod
    def list_all(limit: int = 100) -> list[Lead]:
        rows = get_connection().execute(
            "SELECT * FROM leads ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_lead(r) for r in rows]


def _row_to_lead(row: sqlite3.Row) -> Lead:
    return Lead(
        id=row["id"],
        phone=row["phone"],
        name=row["name"],
        language=Language(row["language"]),
        service_interest=row["service_interest"],
        source=LeadSource(row["source"]),
        scheduled_at=datetime.fromisoformat(row["scheduled_at"]),
        status=LeadStatus(row["status"]),
        zapier_lead_id=row["zapier_lead_id"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )
