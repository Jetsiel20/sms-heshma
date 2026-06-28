# CLAUDE.md — Contexto del proyecto para AI

## Qué es este proyecto

Sistema de automatización SMS/WhatsApp para **Heshma Air Conditioning LLC**
(Heyser Leon, Forney TX). Dos flujos principales:

1. **Lead follow-up** — Lead llega de Facebook Ads → SMS inmediato en < 2 min
2. **Review request** — Trabajo HVAC completado → SMS solicitud reseña Google (45 min delay)

## Stack

- Python 3.13.14 + Flask 3.1.3
- Twilio SDK 9.10.9 (SMS inglés + WhatsApp español)
- Pydantic 2.13.4 + pydantic-settings 2.14.1
- SQLite (dev) → MySQL (prod)
- Sin Redis, sin Celery, sin Docker
- Scheduling: cron jobs del servidor (NO APScheduler in-process)

## Arquitectura de scheduling

Jobs se guardan en DB con campo `scheduled_at`. Script `cron_worker.py` corre cada
5 minutos, lee pendientes y envía. Passenger puede matar el proceso — los jobs
sobreviven en la DB.

## Estructura de carpetas

```
app/
  __init__.py      create_app() — factory pattern, único entry point
  config.py        Settings (Pydantic) — singleton via get_settings()
  models/          SQLite/MySQL via sqlite3 puro (sin ORM pesado)
  services/        sms_service, whatsapp_service, review_tracker
  api/             routes.py (Blueprint), validators.py
  utils/           templates.py, timezone.py, compliance.py
passenger_wsgi.py  Entry point Passenger — expone 'application'
wsgi.py            Entry point desarrollo local
cron_worker.py     Script standalone para cron job — sin Flask
```

## Decisiones de arquitectura

- **Factory pattern** en `create_app()` — testeable, sin globals
- **Repository pattern** planeado para Bloque 2 — la DB es un detalle
- **Services sin estado** — reciben deps por argumento, no las importan
- **Un solo módulo de compliance** (`utils/compliance.py`) — toda la lógica
  TCPA en un lugar. Si la ley cambia, cambias un archivo.
- **cron_worker.py desacoplado de Flask** — puede correr sin la app web

## Compliance TCPA Texas — CRÍTICO

Texas Mini-TCPA vigente desde Sep 1, 2025. Multas $500-$1,500/mensaje.

- Horario SMS: 9 AM – 9 PM L-S | 12 PM – 9 PM Domingo (hora central)
- Máximo 2 mensajes por trabajo/lead
- STOP procesado inmediatamente → blacklist permanente
- Incluir "Reply STOP to unsubscribe" en todos los SMS en inglés
- Toda esta lógica vive en `app/utils/compliance.py`

## Variables de entorno

Ver `.env.example` para la lista completa.
Las más críticas: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `SECRET_KEY`.

En tests: copiar `.env.example` como `.env.test` con valores mock.

## Flujo de datos

```
[Facebook Lead Ads]
        ↓ Zapier POST
[POST /api/v1/webhook/facebook-lead]
        ↓
[validators.py valida + compliance.py verifica blacklist]
        ↓
[Lead guardado en DB con scheduled_at = now]
        ↓
[cron_worker.py detecta pending → sms_service.send()]
        ↓
[Message guardado con status=sent]

[Heyser completa trabajo en dashboard]
        ↓
[POST /api/v1/jobs → Job guardado con scheduled_at = now + 45min]
        ↓
[cron_worker.py detecta pending → sms_service.send() o whatsapp_service.send()]
        ↓
[Si no hay respuesta en 24h → recordatorio (1 solo)]
```

## Mensajes configurados

Ver `app/utils/templates.py` (Bloque 3).

Google Review Link:
`https://search.google.com/local/writereview?placeid=ChIJDzUkFuqtToYRCHA5OYWVMzw`

## Estado de bloques

- [x] Bloque 0 — Investigación
- [x] Bloque 1 — Estructura + Config
- [ ] Bloque 2 — Base de datos + Modelos
- [ ] Bloque 3 — Servicios (SMS, WhatsApp, templates, compliance)
- [ ] Bloque 4 — API endpoints + webhooks
- [ ] Bloque 5 — cron_worker.py
- [ ] Bloque 6 — Dashboard móvil (Bootstrap 5.3, colores Heshma)
- [ ] Bloque 7 — Tests
- [ ] Bloque 8 — Deploy
