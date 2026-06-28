"""
Todos los endpoints de la API REST.

Organización:
  /api/v1/health               — estado del sistema
  /api/v1/jobs                 — trabajos HVAC (crear, listar, actualizar)
  /api/v1/customers            — clientes (listar)
  /api/v1/stats                — estadísticas del sistema
  /api/v1/webhook/facebook-lead — leads de Facebook via Zapier
  /api/v1/webhook/sms          — respuestas SMS entrantes de Twilio
  /api/v1/webhook/whatsapp     — respuestas WhatsApp entrantes de Twilio
  /api/v1/webhook/status       — delivery status callbacks de Twilio

Seguridad:
  - Webhooks Twilio: validados con X-Twilio-Signature (HMAC-SHA1)
  - Webhook Zapier: validado con X-Zapier-Secret
  - Dashboard: requiere sesión autenticada (require_session_auth → JSON 401)
"""

import csv
import hmac
import io
import logging
import pathlib
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, Response, jsonify, make_response, request, session
from pydantic import ValidationError
from twilio.request_validator import RequestValidator

from app.api.validators import CreateJobRequest, FacebookLeadPayload, UpdateJobRequest, normalize_phone
from app.config import get_settings
from app.models.blacklist import BlacklistRepository, OptOutChannel
from app.models.customer import Customer, CustomerRepository, Language
from app.models.job import Job, JobRepository, JobStatus
from app.models.lead import Lead, LeadRepository, LeadSource, LeadStatus
from app.models.message import MessageRepository, MessageStatus
from app.services.notification_service import notify_new_lead
from app.services.review_tracker import process_inbound_sms, process_inbound_whatsapp
from app.database import get_connection
from app.utils.compliance import can_send
from app.utils.timezone import get_texas_now, next_send_window_open

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__)


# ---------------------------------------------------------------------------
# Helpers de respuesta
# ---------------------------------------------------------------------------

def _ok(data: dict | list, status: int = 200) -> Response:
    return jsonify({"success": True, "data": data}), status


def _err(message: str, status: int = 400) -> Response:
    return jsonify({"success": False, "error": message}), status


def _twiml_empty() -> Response:
    """Respuesta vacía TwiML para webhooks de Twilio (no responder al cliente)."""
    resp = make_response('<?xml version="1.0" encoding="UTF-8"?><Response/>', 200)
    resp.headers["Content-Type"] = "text/xml"
    return resp


# ---------------------------------------------------------------------------
# Decoradores de seguridad
# ---------------------------------------------------------------------------

def require_twilio_signature(f):
    """Valida que el request venga de Twilio via X-Twilio-Signature."""
    @wraps(f)
    def decorated(*args, **kwargs):
        cfg       = get_settings()
        validator = RequestValidator(cfg.twilio_auth_token)
        signature = request.headers.get("X-Twilio-Signature", "")
        params    = request.form.to_dict()
        url       = request.url

        if not validator.validate(url, params, signature):
            logger.warning(
                "Twilio signature inválida rechazada | ip=%s | url=%s",
                request.remote_addr,
                url,
            )
            return _err("Unauthorized", 401)
        return f(*args, **kwargs)
    return decorated


def require_session_auth(f):
    """Verifica sesión autenticada del dashboard. Retorna JSON 401 (no redirect)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("authenticated"):
            return _err("Unauthorized", 401)
        return f(*args, **kwargs)
    return decorated


def require_zapier_secret(f):
    """Valida que el request de Zapier incluya el secret correcto."""
    @wraps(f)
    def decorated(*args, **kwargs):
        cfg = get_settings()
        if cfg.zapier_webhook_secret:
            secret = request.headers.get("X-Zapier-Secret", "")
            if not hmac.compare_digest(secret, cfg.zapier_webhook_secret):
                logger.warning(
                    "Zapier secret inválido rechazado | ip=%s",
                    request.remote_addr,
                )
                return _err("Unauthorized", 401)
        return f(*args, **kwargs)
    return decorated


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@api_bp.route("/health", methods=["GET"])
def health() -> Response:
    """
    GET /api/v1/health — estado de la app y del cron_worker.

    cron.status:
      ok      → corrió hace < 10 min (todo bien)
      warning → corrió hace 10-30 min (puede estar demorado)
      error   → corrió hace > 30 min o nunca (cron caído)
      unknown → archivo .cron_heartbeat no existe aún
    """
    heartbeat_path = pathlib.Path(__file__).parent.parent.parent / ".cron_heartbeat"

    cron_status     = "unknown"
    cron_last_run   = None
    cron_minutes_ago = None

    if heartbeat_path.exists():
        try:
            raw      = heartbeat_path.read_text().strip()
            last_run = datetime.fromisoformat(raw)
            if last_run.tzinfo is None:
                last_run = last_run.replace(tzinfo=timezone.utc)
            minutes_ago      = (datetime.now(timezone.utc) - last_run).total_seconds() / 60
            cron_last_run    = last_run.strftime("%Y-%m-%d %H:%M UTC")
            cron_minutes_ago = round(minutes_ago, 1)
            cron_status      = "ok" if minutes_ago < 10 else ("warning" if minutes_ago < 30 else "error")
        except Exception:
            cron_status = "error"

    return _ok({
        "status": "ok",
        "service": "heshma-sms",
        "texas_time": get_texas_now().strftime("%Y-%m-%d %H:%M %Z"),
        "cron": {
            "status":      cron_status,
            "last_run":    cron_last_run,
            "minutes_ago": cron_minutes_ago,
        },
    })


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

@api_bp.route("/jobs", methods=["POST"])
@require_session_auth
def create_job() -> Response:
    """
    POST /api/v1/jobs — Heyser registra un trabajo completado en campo.

    Cuerpo JSON:
      { "phone": "+12145551234", "name": "John", "service": "AC Repair",
        "language": "en", "notes": "..." }

    El sistema calcula automáticamente scheduled_at (now + 45 min).
    Si ese momento cae fuera de la ventana legal, se mueve al próximo
    horario permitido de Texas.
    """
    try:
        body = CreateJobRequest.model_validate(request.get_json(force=True) or {})
    except ValidationError as exc:
        return _err(exc.errors()[0]["msg"], 422)

    cfg = get_settings()

    # Upsert customer
    customer = CustomerRepository.upsert(
        Customer(phone=body.phone, name=body.name, language=body.language)
    )

    # Calcular scheduled_at en UTC
    now_utc      = datetime.now(timezone.utc)
    scheduled_at = now_utc + timedelta(minutes=cfg.review_delay_minutes)

    # Si cae fuera de ventana Texas → mover al próximo horario permitido
    if not can_send(body.phone, scheduled_at).allowed:
        scheduled_at = next_send_window_open(scheduled_at)
        logger.info(
            "Job reagendado por ventana horaria | phone=%s | nuevo scheduled_at=%s",
            body.phone,
            scheduled_at.isoformat(),
        )

    job = JobRepository.create(
        Job(
            customer_id=customer.id,
            service=body.service,
            scheduled_at=scheduled_at,
            notes=body.notes,
        )
    )

    logger.info(
        "Job creado | id=%s | customer=%s | service=%s | scheduled_at=%s",
        job.id,
        body.phone,
        body.service,
        scheduled_at.isoformat(),
    )

    return _ok(_serialize_job(job), 201)


@api_bp.route("/jobs", methods=["GET"])
@require_session_auth
def list_jobs() -> Response:
    """GET /api/v1/jobs — lista los últimos 100 trabajos."""
    limit = min(int(request.args.get("limit", 100)), 500)
    jobs  = JobRepository.list_all(limit=limit)
    return _ok([_serialize_job(j) for j in jobs])


@api_bp.route("/jobs/<int:job_id>", methods=["GET"])
@require_session_auth
def get_job(job_id: int) -> Response:
    """GET /api/v1/jobs/{id} — detalle de un trabajo."""
    job = JobRepository.get_by_id(job_id)
    if not job:
        return _err(f"Job {job_id} no encontrado", 404)
    return _ok(_serialize_job(job))


@api_bp.route("/jobs/<int:job_id>", methods=["PATCH"])
@require_session_auth
def update_job(job_id: int) -> Response:
    """PATCH /api/v1/jobs/{id} — actualiza status o notas de un job."""
    job = JobRepository.get_by_id(job_id)
    if not job:
        return _err(f"Job {job_id} no encontrado", 404)

    try:
        body = UpdateJobRequest.model_validate(request.get_json(force=True) or {})
    except ValidationError as exc:
        return _err(exc.errors()[0]["msg"], 422)

    if body.status:
        JobRepository.update_status(job_id, JobStatus(body.status))

    return _ok(_serialize_job(JobRepository.get_by_id(job_id)))


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------

@api_bp.route("/customers", methods=["GET"])
@require_session_auth
def list_customers() -> Response:
    """GET /api/v1/customers — lista todos los clientes."""
    customers = CustomerRepository.list_all()
    return _ok([_serialize_customer(c) for c in customers])


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@api_bp.route("/stats", methods=["GET"])
@require_session_auth
def stats() -> Response:
    """
    GET /api/v1/stats — estadísticas del sistema para el dashboard.

    Retorna conteos de jobs por status, leads por status,
    mensajes enviados y tasa de conversión a reseña.
    """
    conn = get_connection()

    job_counts = {
        row["status"]: row["total"]
        for row in conn.execute(
            "SELECT status, COUNT(*) AS total FROM jobs GROUP BY status"
        ).fetchall()
    }

    lead_counts = {
        row["status"]: row["total"]
        for row in conn.execute(
            "SELECT status, COUNT(*) AS total FROM leads GROUP BY status"
        ).fetchall()
    }

    msg_counts = {
        row["status"]: row["total"]
        for row in conn.execute(
            "SELECT status, COUNT(*) AS total FROM messages"
            " WHERE message_type != 'internal_alert' GROUP BY status"
        ).fetchall()
    }

    total_jobs      = sum(job_counts.values())
    completed_jobs  = job_counts.get("completed", 0)
    conversion_rate = round(completed_jobs / total_jobs * 100, 1) if total_jobs else 0

    return _ok({
        "jobs": {
            "total": total_jobs,
            "by_status": job_counts,
            "conversion_rate_pct": conversion_rate,
        },
        "leads": {
            "total": sum(lead_counts.values()),
            "by_status": lead_counts,
        },
        "messages": {
            "total": sum(msg_counts.values()),
            "by_status": msg_counts,
        },
    })


# ---------------------------------------------------------------------------
# Webhook — Facebook Lead Ads via Zapier
# ---------------------------------------------------------------------------

@api_bp.route("/webhook/facebook-lead", methods=["POST"])
@require_zapier_secret
def webhook_facebook_lead() -> Response:
    """
    POST /api/v1/webhook/facebook-lead — recibe lead de Facebook via Zapier.

    Zapier envía JSON con los datos del formulario de Facebook Lead Ads.
    El sistema envía un SMS inmediato al lead (scheduled_at = ahora).
    """
    raw = request.get_json(force=True) or {}
    logger.info("Webhook Facebook recibido | payload_keys=%s", list(raw.keys()))

    try:
        payload = FacebookLeadPayload.model_validate(raw)
    except ValidationError as exc:
        logger.error("Payload Facebook inválido | error=%s | raw=%s", exc.errors(), raw)
        return _err(exc.errors()[0]["msg"], 422)

    now_utc = datetime.now(timezone.utc)

    lead = LeadRepository.create(
        Lead(
            phone=payload.phone,
            name=payload.get_name(),
            language=payload.language,
            service_interest=payload.service_interest,
            scheduled_at=now_utc,   # envío inmediato
            zapier_lead_id=payload.lead_id,
        )
    )

    if lead is None:
        # Duplicado detectado por zapier_lead_id
        logger.info("Lead duplicado ignorado | lead_id=%s", payload.lead_id)
        return _ok({"status": "duplicate", "message": "Lead ya procesado"})

    logger.info(
        "Lead Facebook creado | id=%s | phone=%s | name=%s",
        lead.id,
        payload.phone,
        payload.get_name(),
    )

    notify_new_lead(
        phone=payload.phone,
        name=payload.get_name(),
        service=payload.service_interest,
    )

    return _ok({"status": "queued", "lead_id": lead.id}, 201)


# ---------------------------------------------------------------------------
# Webhook — SMS entrante de Twilio
# ---------------------------------------------------------------------------

@api_bp.route("/webhook/sms", methods=["POST"])
@require_twilio_signature
def webhook_sms() -> Response:
    """
    POST /api/v1/webhook/sms — respuesta SMS entrante de un cliente.

    Twilio envía form data con From, Body, y otros campos.
    Responder con TwiML vacío (sin mensaje automático de vuelta).
    """
    from_phone = request.form.get("From", "")
    body       = request.form.get("Body", "")

    if not from_phone:
        return _twiml_empty()

    # Quitar prefijo whatsapp: si Twilio lo incluye en respuestas mixtas
    clean_phone = from_phone.replace("whatsapp:", "")

    action = process_inbound_sms(clean_phone, body)
    logger.info("Webhook SMS procesado | from=%s | action=%s", clean_phone, action)

    return _twiml_empty()


# ---------------------------------------------------------------------------
# Webhook — WhatsApp entrante de Twilio
# ---------------------------------------------------------------------------

@api_bp.route("/webhook/whatsapp", methods=["POST"])
@require_twilio_signature
def webhook_whatsapp() -> Response:
    """
    POST /api/v1/webhook/whatsapp — respuesta WhatsApp entrante de un cliente.
    Twilio envía form data con From (whatsapp:+1...) y Body.
    """
    from_raw   = request.form.get("From", "")
    body       = request.form.get("Body", "")
    from_phone = from_raw.replace("whatsapp:", "")

    if not from_phone:
        return _twiml_empty()

    action = process_inbound_whatsapp(from_phone, body)
    logger.info("Webhook WhatsApp procesado | from=%s | action=%s", from_phone, action)

    return _twiml_empty()


# ---------------------------------------------------------------------------
# Webhook — Delivery status callback de Twilio
# ---------------------------------------------------------------------------

@api_bp.route("/webhook/status", methods=["POST"])
@require_twilio_signature
def webhook_status() -> Response:
    """
    POST /api/v1/webhook/status — Twilio notifica el status de entrega.

    Actualiza el registro del mensaje con el status real (delivered/failed).
    Configurar en Twilio Console → Status Callback URL.
    """
    twilio_sid     = request.form.get("MessageSid", "")
    twilio_status  = request.form.get("MessageStatus", "")
    error_code     = request.form.get("ErrorCode")

    if not twilio_sid:
        return _twiml_empty()

    # Mapear status de Twilio a nuestro MessageStatus
    status_map = {
        "delivered": MessageStatus.DELIVERED,
        "sent":      MessageStatus.SENT,
        "failed":    MessageStatus.FAILED,
        "undelivered": MessageStatus.FAILED,
    }

    our_status = status_map.get(twilio_status)
    if our_status:
        row = get_connection().execute(
            "SELECT id FROM messages WHERE twilio_sid = ?", (twilio_sid,)
        ).fetchone()

        if row:
            MessageRepository.update_status(
                message_id=row["id"],
                status=our_status,
                error_message=f"ErrorCode: {error_code}" if error_code else None,
            )
            logger.info(
                "Delivery status actualizado | sid=%s | status=%s",
                twilio_sid,
                twilio_status,
            )

    return _twiml_empty()


# ---------------------------------------------------------------------------
# Blacklist
# ---------------------------------------------------------------------------

@api_bp.route("/blacklist", methods=["GET"])
@require_session_auth
def list_blacklist() -> Response:
    """GET /api/v1/blacklist — lista todos los números bloqueados."""
    entries = BlacklistRepository.list_all()
    return _ok([{
        "phone":             e.phone,
        "channel":           str(e.opt_out_channel),
        "opt_out_at":        e.opt_out_at.isoformat() if e.opt_out_at else None,
        "confirmation_sent": e.confirmation_sent,
    } for e in entries])


@api_bp.route("/blacklist", methods=["POST"])
@require_session_auth
def add_blacklist() -> Response:
    """POST /api/v1/blacklist — agrega un número manualmente (petición por teléfono)."""
    raw       = request.get_json(force=True) or {}
    phone_raw = raw.get("phone", "").strip()
    if not phone_raw:
        return _err("Se requiere el campo 'phone'", 400)
    try:
        phone = normalize_phone(phone_raw)
    except ValueError as exc:
        return _err(str(exc), 422)

    entry = BlacklistRepository.add(phone, OptOutChannel.PHONE)
    logger.info("Número bloqueado manualmente | phone=%s", phone)
    return _ok({
        "phone":      entry.phone,
        "channel":    str(entry.opt_out_channel),
        "opt_out_at": entry.opt_out_at.isoformat() if entry.opt_out_at else None,
    }, 201)


@api_bp.route("/blacklist/<path:phone>", methods=["DELETE"])
@require_session_auth
def remove_blacklist(phone: str) -> Response:
    """DELETE /api/v1/blacklist/<phone> — elimina un número de la blacklist."""
    removed = BlacklistRepository.remove(phone)
    if not removed:
        return _err(f"Número {phone} no está en la blacklist", 404)
    logger.info("Número removido de blacklist | phone=%s", phone)
    return _ok({"removed": True, "phone": phone})


# ---------------------------------------------------------------------------
# Feed de actividad reciente
# ---------------------------------------------------------------------------

@api_bp.route("/activity", methods=["GET"])
@require_session_auth
def activity() -> Response:
    """
    GET /api/v1/activity — eventos recientes del sistema (últimos 7 días, máx 15).

    Combina leads, jobs y mensajes enviados en un timeline ordenado por fecha.
    Excluye alertas internas (internal_alert) para mostrar solo actividad de clientes.
    """
    rows = get_connection().execute("""
        SELECT 'lead'       AS type,
               name || COALESCE(' — ' || service_interest, '') AS detail,
               phone,
               created_at  AS event_time
        FROM   leads
        WHERE  created_at >= datetime('now', '-7 days')

        UNION ALL

        SELECT 'job'        AS type,
               service      AS detail,
               NULL         AS phone,
               created_at   AS event_time
        FROM   jobs
        WHERE  created_at >= datetime('now', '-7 days')

        UNION ALL

        SELECT 'msg_' || message_type  AS type,
               status                  AS detail,
               to_phone                AS phone,
               COALESCE(sent_at, created_at) AS event_time
        FROM   messages
        WHERE  message_type != 'internal_alert'
          AND  created_at >= datetime('now', '-7 days')

        ORDER  BY event_time DESC
        LIMIT  15
    """).fetchall()

    return _ok([
        {
            "type":  row["type"],
            "detail": row["detail"],
            "phone":  row["phone"],
            "time":   row["event_time"],
        }
        for row in rows
    ])


# ---------------------------------------------------------------------------
# Importación masiva de leads desde CSV
# ---------------------------------------------------------------------------

@api_bp.route("/leads/import", methods=["POST"])
@require_session_auth
def import_leads() -> Response:
    """
    POST /api/v1/leads/import — importa contactos desde CSV en masa.

    Multipart form data:
      csv_file : archivo .csv (requerido)
      language : 'en' | 'es' — idioma por defecto si no viene en el CSV (default: en)
      service  : servicio de interés por defecto (opcional)

    Retorna resumen: imported, blacklisted, duplicate, failed, errors (max 20).
    """
    file = request.files.get("csv_file")
    if not file or not file.filename:
        return _err("Se requiere un archivo CSV", 400)
    if not file.filename.lower().endswith(".csv"):
        return _err("El archivo debe tener extensión .csv", 400)

    lang_raw = request.form.get("language", "en")
    try:
        default_lang = Language(lang_raw)
    except ValueError:
        default_lang = Language.EN

    default_service = (request.form.get("service") or "").strip() or None

    try:
        content = file.read().decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(content)))
    except Exception as exc:
        return _err(f"Error leyendo CSV: {exc}", 400)

    if len(rows) > 1000:
        return _err("Máximo 1,000 contactos por importación", 400)

    def _field(row: dict, *keys: str) -> str:
        for k in keys:
            v = row.get(k) or row.get(k.lower()) or row.get(k.capitalize()) or ""
            if v.strip():
                return v.strip()
        return ""

    def _parse_lang(raw: str | None) -> Language:
        if not raw:
            return default_lang
        v = raw.strip().lower()
        if v in ("es", "español", "spanish"):
            return Language.ES
        if v in ("en", "english", "inglés"):
            return Language.EN
        return default_lang

    now_utc = datetime.now(timezone.utc)
    seen: set[str] = set()
    n_ok = n_bl = n_dup = n_fail = 0
    errors: list[dict] = []

    for i, row in enumerate(rows, start=1):
        raw_phone = _field(row, "phone", "Phone", "telephone")
        if not raw_phone:
            n_fail += 1
            errors.append({"row": i, "reason": "Teléfono vacío"})
            continue

        try:
            phone = normalize_phone(raw_phone)
        except ValueError:
            n_fail += 1
            errors.append({"row": i, "phone": raw_phone, "reason": "Teléfono inválido"})
            continue

        name = _field(row, "name", "full_name", "Name", "Full Name")
        if not name:
            n_fail += 1
            errors.append({"row": i, "phone": phone, "reason": "Nombre vacío"})
            continue

        if phone in seen:
            n_dup += 1
            continue
        seen.add(phone)

        if BlacklistRepository.is_blocked(phone):
            n_bl += 1
            continue

        lang    = _parse_lang(_field(row, "language", "Language") or None)
        service = _field(row, "service_interest", "service", "Service") or default_service

        result = LeadRepository.create(Lead(
            phone=phone,
            name=name,
            language=lang,
            scheduled_at=now_utc,
            service_interest=service or None,
            source=LeadSource.MANUAL,
            status=LeadStatus.PENDING,
            zapier_lead_id=None,
        ))
        if result:
            n_ok += 1
        else:
            n_dup += 1

    logger.info(
        "Importación masiva | total=%d | ok=%d | bl=%d | dup=%d | fail=%d",
        n_ok + n_bl + n_dup + n_fail, n_ok, n_bl, n_dup, n_fail,
    )

    return _ok({
        "total":       n_ok + n_bl + n_dup + n_fail,
        "imported":    n_ok,
        "blacklisted": n_bl,
        "duplicate":   n_dup,
        "failed":      n_fail,
        "errors":      errors[:20],
    })


# ---------------------------------------------------------------------------
# Serializadores privados
# ---------------------------------------------------------------------------

def _serialize_job(job) -> dict:
    return {
        "id":           job.id,
        "customer_id":  job.customer_id,
        "service":      job.service,
        "status":       str(job.status),
        "scheduled_at": job.scheduled_at.isoformat() if job.scheduled_at else None,
        "reminder_at":  job.reminder_at.isoformat() if job.reminder_at else None,
        "notes":        job.notes,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "created_at":   job.created_at.isoformat() if job.created_at else None,
    }


def _serialize_customer(customer) -> dict:
    return {
        "id":         customer.id,
        "phone":      customer.phone,
        "name":       customer.name,
        "language":   str(customer.language),
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
    }
