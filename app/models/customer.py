"""
Modelo Customer y su repositorio de base de datos.

Customer representa un cliente único, deduplicado por número de teléfono.
Un cliente puede tener múltiples jobs a lo largo del tiempo.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.database import get_connection

logger = logging.getLogger(__name__)


class Language(StrEnum):
    EN = "en"   # Inglés → SMS
    ES = "es"   # Español → WhatsApp preferido


@dataclass
class Customer:
    """Representación en memoria de un cliente."""

    phone: str
    name: str
    language: Language
    id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.phone.startswith("+"):
            raise ValueError(f"Phone debe estar en formato E.164 (+1...): {self.phone!r}")
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")


class CustomerRepository:
    """
    Acceso a datos para Customer. Sin lógica de negocio.
    Todos los métodos son estáticos — no hay estado en el repositorio.
    """

    @staticmethod
    def get_by_phone(phone: str) -> Customer | None:
        """Busca un cliente por teléfono. Retorna None si no existe."""
        row = get_connection().execute(
            "SELECT * FROM customers WHERE phone = ?", (phone,)
        ).fetchone()
        return _row_to_customer(row) if row else None

    @staticmethod
    def get_by_id(customer_id: int) -> Customer | None:
        """Busca un cliente por ID. Retorna None si no existe."""
        row = get_connection().execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        return _row_to_customer(row) if row else None

    @staticmethod
    def upsert(customer: Customer) -> Customer:
        """
        Inserta un cliente nuevo o actualiza nombre e idioma si ya existe.
        La deduplicación es por teléfono (campo UNIQUE en DB).
        Retorna el Customer con el id asignado.
        """
        conn = get_connection()
        conn.execute(
            """
            INSERT INTO customers (phone, name, language)
            VALUES (?, ?, ?)
            ON CONFLICT(phone) DO UPDATE SET
                name       = excluded.name,
                language   = excluded.language,
                updated_at = strftime('%Y-%m-%dT%H:%M:%S', 'now')
            """,
            (customer.phone, customer.name, str(customer.language)),
        )
        conn.commit()
        logger.debug("Customer upserted | phone=%s", customer.phone)
        return CustomerRepository.get_by_phone(customer.phone)  # type: ignore[return-value]

    @staticmethod
    def list_all() -> list[Customer]:
        """Retorna todos los clientes ordenados por fecha de creación desc."""
        rows = get_connection().execute(
            "SELECT * FROM customers ORDER BY created_at DESC"
        ).fetchall()
        return [_row_to_customer(r) for r in rows]


def _row_to_customer(row: sqlite3.Row) -> Customer:
    return Customer(
        id=row["id"],
        phone=row["phone"],
        name=row["name"],
        language=Language(row["language"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
