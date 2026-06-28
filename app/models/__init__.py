"""Exportaciones públicas del paquete models."""

from app.models.blacklist import BlacklistEntry, BlacklistRepository, OptOutChannel
from app.models.customer import Customer, CustomerRepository, Language
from app.models.job import Job, JobRepository, JobStatus
from app.models.lead import Lead, LeadRepository, LeadSource, LeadStatus
from app.models.message import (
    Message,
    MessageChannel,
    MessageRepository,
    MessageStatus,
    MessageType,
)

__all__ = [
    # Customer
    "Customer",
    "CustomerRepository",
    "Language",
    # Job
    "Job",
    "JobRepository",
    "JobStatus",
    # Lead
    "Lead",
    "LeadRepository",
    "LeadSource",
    "LeadStatus",
    # Message
    "Message",
    "MessageChannel",
    "MessageRepository",
    "MessageStatus",
    "MessageType",
    # Blacklist
    "BlacklistEntry",
    "BlacklistRepository",
    "OptOutChannel",
]
