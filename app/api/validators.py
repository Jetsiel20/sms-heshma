"""
Modelos Pydantic v2 para validación de requests entrantes.

Cada endpoint tiene su propio modelo. Esto garantiza que los datos
lleguen limpios y tipados antes de tocar la base de datos.
"""

import re
from pydantic import BaseModel, field_validator, model_validator

from app.models.customer import Language

# Regex E.164: + seguido de 7-15 dígitos
_E164_RE = re.compile(r"^\+\d{7,15}$")


def normalize_phone(raw: str) -> str:
    """
    Normaliza un número de teléfono a formato E.164 (+1XXXXXXXXXX).

    Acepta formatos comunes de Facebook Lead Ads y usuarios:
      (214) 555-1234  →  +12145551234
      214-555-1234    →  +12145551234
      12145551234     →  +12145551234
      2145551234      →  +12145551234  (asume USA +1)
      +12145551234    →  +12145551234  (ya correcto)
    """
    # Quitar todo excepto dígitos y el + inicial
    digits = re.sub(r"[^\d+]", "", raw.strip())

    if digits.startswith("+"):
        candidate = digits
    elif digits.startswith("1") and len(digits) == 11:
        candidate = f"+{digits}"
    elif len(digits) == 10:
        candidate = f"+1{digits}"
    else:
        candidate = f"+{digits}"

    if not _E164_RE.match(candidate):
        raise ValueError(
            f"No se pudo normalizar el teléfono a E.164: {raw!r} → {candidate!r}"
        )
    return candidate


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class CreateJobRequest(BaseModel):
    """Cuerpo del POST /api/v1/jobs — Heyser registra un trabajo completado."""

    phone: str
    name: str
    service: str
    language: Language
    notes: str | None = None

    @field_validator("phone", mode="before")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return normalize_phone(v)

    @field_validator("name", "service", mode="before")
    @classmethod
    def validate_non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("El campo no puede estar vacío")
        return v.strip()


class UpdateJobRequest(BaseModel):
    """Cuerpo del PATCH /api/v1/jobs/{id} — actualizaciones parciales."""

    status: str | None = None
    notes: str | None = None

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str | None) -> str | None:
        allowed = {"pending", "sent", "reminded", "completed", "opted_out", "cancelled"}
        if v is not None and v not in allowed:
            raise ValueError(f"Status inválido: {v!r}. Permitidos: {allowed}")
        return v


# ---------------------------------------------------------------------------
# Facebook Lead Ads (via Zapier)
# ---------------------------------------------------------------------------

class FacebookLeadPayload(BaseModel):
    """
    Payload de Zapier cuando llega un lead de Facebook Lead Ads.

    Zapier puede enviar los campos en distintos nombres dependiendo
    de la configuración del formulario de Facebook. Este modelo
    acepta las variaciones más comunes.
    """

    # Teléfono — campo obligatorio
    phone: str

    # Nombre — Zapier puede enviarlo como 'full_name', 'name', o separado
    full_name: str | None = None
    name: str | None = None
    first_name: str | None = None
    last_name: str | None = None

    # Metadatos del lead
    language: Language = Language.ES       # default español para leads Facebook
    service_interest: str | None = None
    lead_id: str | None = None            # Facebook Lead ID para deduplicación
    email: str | None = None              # no usado en v1, guardado para referencia

    @field_validator("phone", mode="before")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        return normalize_phone(v)

    @model_validator(mode="after")
    def resolve_name(self) -> "FacebookLeadPayload":
        """Resuelve el nombre del lead desde cualquier combinación de campos."""
        if self.full_name and self.full_name.strip():
            return self
        if self.name and self.name.strip():
            self.full_name = self.name
            return self
        parts = [p for p in [self.first_name, self.last_name] if p and p.strip()]
        self.full_name = " ".join(parts) if parts else "Cliente"
        return self

    def get_name(self) -> str:
        return (self.full_name or "Cliente").strip()
