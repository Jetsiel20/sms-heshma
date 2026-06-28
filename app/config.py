"""
Configuración centralizada con Pydantic Settings v2.

Todas las variables de entorno se leen desde .env o el entorno del sistema.
Un solo punto de verdad para toda la configuración de la aplicación.
"""

import logging
from enum import StrEnum
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TESTING = "testing"


class Settings(BaseSettings):
    """
    Configuración de la aplicación. Lee variables desde .env o entorno del sistema.
    Usar get_settings() en lugar de instanciar directamente.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Twilio
    # ------------------------------------------------------------------
    twilio_account_sid: str
    twilio_auth_token: str
    twilio_sms_number: str
    twilio_whatsapp_number: str

    # ------------------------------------------------------------------
    # Base de datos
    # ------------------------------------------------------------------
    database_url: str = "sqlite:///heshma.db"

    # ------------------------------------------------------------------
    # Flask
    # ------------------------------------------------------------------
    secret_key: str
    flask_env: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"

    # ------------------------------------------------------------------
    # Negocio
    # ------------------------------------------------------------------
    business_name: str = "Heshma Air Conditioning"
    business_owner: str = "Heyser"
    business_phone: str = "+12144071394"
    timezone: str = "America/Chicago"
    google_review_link: str

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------
    review_delay_minutes: int = 45
    reminder_delay_hours: int = 24

    # ------------------------------------------------------------------
    # Compliance TCPA Texas — no cambiar sin asesoría legal
    # ------------------------------------------------------------------
    send_window_start_hour: int = 9       # 9 AM lunes-sábado
    send_window_end_hour: int = 21        # 9 PM todos los días
    send_window_sunday_start_hour: int = 12  # 12 PM domingo
    max_messages_per_job: int = 2

    # ------------------------------------------------------------------
    # Seguridad
    # ------------------------------------------------------------------
    zapier_webhook_secret: str | None = None
    dashboard_password: str = "heshma2025"

    # ------------------------------------------------------------------
    # Validadores
    # ------------------------------------------------------------------

    @field_validator("twilio_sms_number")
    @classmethod
    def validate_sms_number(cls, v: str) -> str:
        if not v.startswith("+"):
            raise ValueError(
                f"TWILIO_SMS_NUMBER debe estar en formato E.164 (ej: +12145551234), recibido: {v}"
            )
        return v

    @field_validator("twilio_whatsapp_number")
    @classmethod
    def validate_whatsapp_number(cls, v: str) -> str:
        if not v.startswith("whatsapp:+"):
            raise ValueError(
                f"TWILIO_WHATSAPP_NUMBER debe estar en formato whatsapp:+1XXXXXXXXXX, recibido: {v}"
            )
        return v

    @field_validator("send_window_start_hour", "send_window_end_hour", "send_window_sunday_start_hour")
    @classmethod
    def validate_hour(cls, v: int) -> int:
        if not 0 <= v <= 23:
            raise ValueError(f"Hora debe estar entre 0 y 23, recibido: {v}")
        return v

    @field_validator("review_delay_minutes")
    @classmethod
    def validate_review_delay(cls, v: int) -> int:
        if not 15 <= v <= 120:
            raise ValueError(f"REVIEW_DELAY_MINUTES debe estar entre 15 y 120, recibido: {v}")
        return v

    # ------------------------------------------------------------------
    # Propiedades computadas
    # ------------------------------------------------------------------

    @property
    def is_production(self) -> bool:
        return self.flask_env == Environment.PRODUCTION

    @property
    def is_testing(self) -> bool:
        return self.flask_env == Environment.TESTING

    @property
    def is_development(self) -> bool:
        return self.flask_env == Environment.DEVELOPMENT


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Retorna la instancia singleton de Settings.
    En tests, limpiar con: get_settings.cache_clear()
    """
    settings = Settings()
    logger.debug("Settings cargadas | env=%s | db=%s", settings.flask_env, settings.database_url)
    return settings
