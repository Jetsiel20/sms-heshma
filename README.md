# Heshma Air Conditioning — SMS Automation System

Sistema de automatización SMS/WhatsApp para **Heshma Air Conditioning LLC**
CEO: Heyser Leon | Forney, TX | TACLA #120129E | (214) 407-1394
Stack: Python 3.13.14 + Flask 3.1.3 + Twilio 9.10.9 + SQLite → MySQL

---

## Qué hace este sistema

Automatiza dos momentos críticos del negocio que sin este sistema se pierden:

### Flujo 1 — Respuesta inmediata a leads de Facebook Ads

```text
Lead llena formulario Facebook
        ↓
Facebook → Zapier → POST /api/v1/webhook/facebook-lead
        ↓
SMS automático al lead en < 2 minutos
        ↓
Si Heyser no llama en 30 min → recordatorio interno
```

**Por qué importa:** Responder en < 5 min hace al lead **21x más probable de convertirse**.
Sin automatización, el lead llama al competidor.

### Flujo 2 — Solicitud de reseña Google post-servicio

```text
Heyser completa trabajo en campo
        ↓
Abre dashboard móvil → ingresa nombre + teléfono + servicio + idioma
        ↓
Sistema espera 45 minutos (cliente todavía contento)
        ↓
SMS/WhatsApp personalizado con link Google Review
        ↓
Sin respuesta en 24h → 1 recordatorio (máximo, cumple TCPA)
```

**Por qué importa:** Tasa de reseña manual = 5-10%. Con sistema = 20-35%.
Google 3-pack en TX requiere 75-200+ reviews. Cada trabajo sin reseña es visibilidad perdida.

---

## Números que justifican el sistema

| Métrica | Sin sistema | Con sistema |
| --- | --- | --- |
| Reviews Google/mes | 2-5 | 15-30 |
| Tasa respuesta reseña | 5-10% | 20-35% |
| Tiempo invertido/semana | 3-5 horas | 15 minutos |
| Response time leads | Variable | < 2 minutos |
| SMS open rate | — | 98% |

---

## Stack tecnológico

```text
Python 3.13.14       — latest stable, soporte hasta Oct 2029
Flask 3.1.3          — API REST + webhooks
Twilio SDK 9.10.9    — SMS (inglés) + WhatsApp (español)
Pydantic 2.13.4      — validación de datos
pydantic-settings 2.14.1 — variables de entorno tipadas
pytz 2025.2          — timezone America/Chicago (Texas)
python-dotenv 1.1.0  — carga de .env
```

> Python 3.14.6 existe pero Twilio SDK solo certifica hasta 3.13. Usamos 3.13.14.

Sin Redis. Sin Celery. Sin Docker. Scheduling via cron jobs del servidor.

---

## Arquitectura de scheduling

No hay scheduler in-process. Los jobs se guardan en base de datos con timestamp
`scheduled_at` y un script cron los procesa cada 5 minutos.

```text
[Evento] → [DB: scheduled_at = now + delay, status = pending]
                              ↓
                    [Cron cada 5 min]
                              ↓
              [Lee pending donde scheduled_at <= NOW]
                              ↓
                    [Envía SMS → status = sent]
```

Esto garantiza que los mensajes no se pierden aunque el servidor reinicie.

---

## Estructura del proyecto

```text
sms-heshma/
├── app/
│   ├── __init__.py          — create_app(), factory pattern
│   ├── config.py            — Settings con Pydantic
│   ├── database.py          — conexión SQLite/MySQL
│   ├── models/
│   │   ├── customer.py      — clientes
│   │   ├── job.py           — trabajos completados
│   │   ├── lead.py          — leads de Facebook
│   │   └── message.py       — log de mensajes enviados
│   ├── services/
│   │   ├── sms_service.py   — envío SMS via Twilio
│   │   ├── whatsapp_service.py — envío WhatsApp via Twilio
│   │   └── review_tracker.py   — seguimiento de reseñas
│   ├── api/
│   │   ├── routes.py        — todos los endpoints
│   │   └── validators.py    — validación de requests
│   └── utils/
│       ├── templates.py     — mensajes SMS/WhatsApp
│       ├── timezone.py      — manejo hora central Texas
│       └── compliance.py    — reglas TCPA, blacklist STOP
├── dashboard/
│   └── index.html           — UI móvil para Heyser
├── tests/
│   ├── test_sms.py
│   ├── test_compliance.py
│   └── test_scheduler.py
├── cron_worker.py           — script que ejecuta el cron job
├── passenger_wsgi.py        — entry point para Phusion Passenger
├── requirements.txt
├── .env.example
└── README.md
```

---

## API Endpoints

| Método | Endpoint | Función |
| --- | --- | --- |
| `POST` | `/api/v1/jobs` | Crear trabajo completado |
| `GET` | `/api/v1/jobs` | Listar trabajos |
| `PATCH` | `/api/v1/jobs/{id}` | Actualizar trabajo |
| `POST` | `/api/v1/leads` | Crear lead manual |
| `GET` | `/api/v1/customers` | Listar clientes |
| `GET` | `/api/v1/stats` | Estadísticas del sistema |
| `POST` | `/api/v1/webhook/facebook-lead` | Recibir lead de Zapier |
| `POST` | `/api/v1/webhook/sms` | Recibir respuestas de Twilio |
| `POST` | `/api/v1/webhook/optout` | Manejar STOP |
| `GET` | `/api/v1/health` | Health check |

---

## Compliance TCPA — Texas (CRÍTICO)

**Texas Mini-TCPA activo desde Sep 1, 2025. Multas: $500-$1,500 por mensaje.**

Reglas implementadas en el sistema:

- Horario permitido: **9:00 AM – 9:00 PM** lunes-sábado (hora central)
- Horario domingo: **12:00 PM – 9:00 PM** (hora central)
- Máximo **2 mensajes por trabajo** (inicial + 1 recordatorio)
- `Reply STOP to unsubscribe` en TODOS los SMS en inglés
- Blacklist permanente al recibir STOP — procesado inmediatamente
- 1 SMS de confirmación de baja permitido (sin contenido promocional)
- Aceptar opt-out por cualquier canal (FCC rules, Apr 11, 2025)

---

## Mensajes configurados

### Inglés — SMS (clientes anglosajones 60%)

**Lead Facebook:**

> Hi [Name]! This is Heyser from Heshma Air Conditioning.
> Got your request for AC service. I'll call you within 30 minutes!
> Heshma Air Conditioning (214) 407-1394
> Reply STOP to unsubscribe.

**Reseña Google:**

> Hi [Name]! This is Heyser from Heshma Air Conditioning.
> Really glad we could get your [service] sorted today!
> If you have 60 seconds, an honest Google review means the world to us: [link]
> Thanks neighbor! — Heyser (214) 407-1394
> Reply STOP to unsubscribe.

### Español — WhatsApp (clientes latinos 40%)

**Lead Facebook:**

> Hola [Nombre]! Soy Heyser de Heshma Air Conditioning.
> Recibí tu solicitud de servicio. Te llamo en unos 30 minutos!
> (214) 407-1394

**Reseña Google:**

> Hola [Nombre]! Soy Heyser de Heshma Air Conditioning.
> Me da gusto que quedaron con el [servicio] funcionando!
> Si puedes dejarnos una reseña en Google nos ayudas muchísimo: [link]
> Gracias! — Heyser (214) 407-1394

---

## Google Review Link

```text
https://search.google.com/local/writereview?placeid=ChIJDzUkFuqtToYRCHA5OYWVMzw
```

---

## Integraciones

### Activas en v1

- **Facebook Lead Ads → Zapier → webhook** (leads automáticos)
- **Twilio SMS** (inglés)
- **Twilio WhatsApp** (español, requiere template aprobado por Meta)

### Futuras (arquitectura preparada)

- Google Business Profile (webhook al recibir reseña)
- Jobber / Housecall Pro (trigger al cerrar trabajo)
- Google Calendar (recordatorios pre-visita)
- QuickBooks (trigger al cerrar factura)
- Formulario del sitio web heshmaairconditioning.com

---

## Deployment — Phusion Passenger (cPanel)

El servidor usa Phusion Passenger via Application Manager en cPanel.
El entry point **debe llamarse exactamente** `passenger_wsgi.py`.

```python
# passenger_wsgi.py
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from app import create_app
application = create_app()
```

**Para reiniciar la app:**

```bash
touch tmp/restart.txt
```

No usar el botón Restart de cPanel — sobreescribe `passenger_wsgi.py`.

---

## Variables de entorno requeridas

```bash
# Twilio
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_SMS_NUMBER=+1XXXXXXXXXX
TWILIO_WHATSAPP_NUMBER=whatsapp:+1XXXXXXXXXX

# Base de datos
DATABASE_URL=sqlite:///heshma.db

# App
SECRET_KEY=cambia-esto-por-algo-seguro
FLASK_ENV=production
GOOGLE_REVIEW_LINK=https://search.google.com/local/writereview?placeid=ChIJDzUkFuqtToYRCHA5OYWVMzw

# Negocio
BUSINESS_PHONE=+12144071394
BUSINESS_NAME=Heshma Air Conditioning
TIMEZONE=America/Chicago
REVIEW_DELAY_MINUTES=45
REMINDER_DELAY_HOURS=24
```

---

## Diseño del Dashboard

UI móvil para Heyser (Bootstrap 5.3). Colores consistentes con heshmaairconditioning.com.

```text
Primario:  #1E3A5F  — azul oscuro (header, botones principales)
Acento:    #F4A820  — naranja/dorado (CTAs, badges de estado)
Fondo:     #FFFFFF  — blanco
Texto:     #1A1A1A  — casi negro
Éxito:     #16A34A  — verde (SMS enviado, reseña recibida)
Alerta:    #DC2626  — rojo (STOP recibido, error)
Muted:     #6B7280  — gris (texto secundario)
```

**Fuente:** System UI stack (sin Google Fonts — carga más rápido en campo)
**Diseño:** Mobile-first, pantalla principal de una sola acción: "Enviar solicitud de reseña"

---

## Estado del proyecto

- [x] Bloque 0 — Investigación completa (versiones, APIs, compliance, arquitectura)
- [ ] Bloque 1 — Estructura de carpetas + config.py + requirements.txt
- [ ] Bloque 2 — Base de datos + modelos
- [ ] Bloque 3 — Servicios Twilio (SMS + WhatsApp)
- [ ] Bloque 4 — API endpoints + webhooks
- [ ] Bloque 5 — cron_worker.py (scheduler)
- [ ] Bloque 6 — Dashboard móvil para Heyser
- [ ] Bloque 7 — Tests
- [ ] Bloque 8 — Deploy en servidor
