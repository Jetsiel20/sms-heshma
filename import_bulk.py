#!/usr/bin/env python3
"""
import_bulk.py — Importación masiva de contactos para campañas de SMS.

Uso:
    python import_bulk.py contactos.csv
    python import_bulk.py contactos.csv --language es
    python import_bulk.py contactos.csv --service "AC Repair"
    python import_bulk.py contactos.csv --dry-run

Formato CSV (primera fila = encabezados):
    phone,name,language,service_interest
    (214) 555-1234,John Smith,,AC Repair
    2145559876,Maria Lopez,es,HVAC Maintenance

Columnas:
    phone            Requerido. Cualquier formato: (XXX) XXX-XXXX, XXX-XXX-XXXX, E.164, etc.
    name             Requerido. Nombre completo del contacto.
    language         Opcional. 'en' o 'es'. Si no está, usa --language (default: en).
    service_interest Opcional. Tipo de servicio de interés.

Los leads importados se colocan en status=pending con scheduled_at=ahora (UTC).
El cron_worker los procesará en el siguiente ciclo (máximo 5 minutos).
Compliance TCPA: ventana horaria y blacklist se verifican en el momento del envío.
"""

import argparse
import csv
import logging
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Path setup — DEBE ir antes de cualquier import de app.*
# os.chdir() garantiza que pydantic-settings encuentre el .env
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_ROOT)
sys.path.insert(0, PROJECT_ROOT)

from app.api.validators import normalize_phone
from app.database import close_connection, init_db
from app.models.blacklist import BlacklistRepository
from app.models.customer import Language
from app.models.lead import Lead, LeadRepository, LeadSource, LeadStatus

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Importa contactos desde un CSV a la cola de leads para envío masivo de SMS."
    )
    parser.add_argument(
        "csv_file",
        help="Ruta al archivo CSV con los contactos.",
    )
    parser.add_argument(
        "--language",
        choices=["en", "es"],
        default="en",
        help="Idioma por defecto si no viene en el CSV (default: en → SMS inglés).",
    )
    parser.add_argument(
        "--service",
        default=None,
        metavar="SERVICE",
        help="Servicio de interés por defecto si no viene en el CSV (ej. 'AC Repair').",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Muestra qué se importaría sin escribir a la base de datos.",
    )
    return parser.parse_args()


def _detect_language(raw: str | None, default: Language) -> Language:
    """Parsea el campo language del CSV, retorna default si vacío o desconocido."""
    if not raw:
        return default
    v = raw.strip().lower()
    if v in ("es", "español", "spanish", "spa"):
        return Language.ES
    if v in ("en", "english", "inglés", "eng"):
        return Language.EN
    return default


def _get_field(row: dict, *keys: str, fallback: str = "") -> str:
    """Lee la primera clave encontrada en un dict, case-insensitive en claves comunes."""
    for key in keys:
        val = row.get(key) or row.get(key.lower()) or row.get(key.capitalize()) or ""
        if val.strip():
            return val.strip()
    return fallback


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    args = _parse_args()
    csv_path = args.csv_file
    default_lang = Language(args.language)
    default_service = (args.service or "").strip() or None
    dry_run = args.dry_run

    if not os.path.isfile(csv_path):
        print(f"ERROR: No se encontró el archivo '{csv_path}'")
        sys.exit(1)

    if dry_run:
        print("=== MODO DRY-RUN — nada se escribirá a la base de datos ===\n")

    init_db()

    try:
        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except Exception as exc:
        print(f"ERROR leyendo CSV: {exc}")
        close_connection()
        sys.exit(1)

    print(f"Procesando {len(rows)} filas desde '{csv_path}'...\n")

    now_utc = datetime.now(timezone.utc)
    seen_phones: set[str] = set()
    n_ok = n_blacklist = n_dup = n_fail = 0

    for i, row in enumerate(rows, start=1):
        raw_phone = _get_field(row, "phone", "Phone", "telephone")
        if not raw_phone:
            print(f"  [{i:>4}] SKIP   — teléfono vacío | fila: {dict(row)}")
            n_fail += 1
            continue

        try:
            phone = normalize_phone(raw_phone)
        except ValueError:
            print(f"  [{i:>4}] SKIP   — teléfono inválido: {raw_phone!r}")
            n_fail += 1
            continue

        name = _get_field(row, "name", "full_name", "Name", "Full Name")
        if not name:
            print(f"  [{i:>4}] SKIP   — nombre vacío | phone: {phone}")
            n_fail += 1
            continue

        if phone in seen_phones:
            print(f"  [{i:>4}] SKIP   — duplicado en CSV: {phone} ({name})")
            n_dup += 1
            continue
        seen_phones.add(phone)

        if BlacklistRepository.is_blocked(phone):
            print(f"  [{i:>4}] SKIP   — en blacklist: {phone} ({name})")
            n_blacklist += 1
            continue

        lang = _detect_language(_get_field(row, "language", "Language") or None, default_lang)
        service = (
            _get_field(row, "service_interest", "service", "Service", "service interest")
            or default_service
            or None
        )

        lead = Lead(
            phone=phone,
            name=name,
            language=lang,
            scheduled_at=now_utc,
            service_interest=service,
            source=LeadSource.MANUAL,
            status=LeadStatus.PENDING,
            zapier_lead_id=None,
        )

        if dry_run:
            print(f"  [{i:>4}] PREVIEW — {phone} | {name} | {lang} | {service or '—'}")
            n_ok += 1
            continue

        result = LeadRepository.create(lead)
        if result:
            print(f"  [{i:>4}] OK     — {phone} | {name} | {lang} | {service or '—'}")
            n_ok += 1
        else:
            print(f"  [{i:>4}] SKIP   — ya existe en DB: {phone}")
            n_dup += 1

    close_connection()

    total = n_ok + n_blacklist + n_dup + n_fail
    print()
    print("=" * 55)
    print("  RESUMEN DE IMPORTACIÓN")
    print("=" * 55)
    print(f"  Total filas procesadas : {total}")
    print(f"  Importados             : {n_ok}")
    print(f"  Saltados (blacklist)   : {n_blacklist}")
    print(f"  Saltados (duplicados)  : {n_dup}")
    print(f"  Fallidos (datos malos) : {n_fail}")
    print("=" * 55)

    if dry_run:
        print("\nDry-run completado. Ejecuta sin --dry-run para importar de verdad.")
    elif n_ok > 0:
        print(f"\n{n_ok} lead(s) en cola.")
        print("El cron_worker los procesará en los próximos 5 minutos.")
        print("TCPA: ventana horaria y blacklist se verifican al momento del envío.")


if __name__ == "__main__":
    main()
