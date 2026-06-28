"""
Entry point para Phusion Passenger (cPanel Application Manager).

REGLAS DE ORO:
  1. Este archivo debe llamarse exactamente 'passenger_wsgi.py'
  2. El objeto WSGI debe llamarse exactamente 'application'
  3. NUNCA llamar application.run() aquí
  4. Para recargar la app: touch tmp/restart.txt
     NO usar el botón Restart de cPanel — sobreescribe este archivo

Referencia: https://www.phusionpassenger.com/library/deploy/wsgi_spec.html
"""

import sys
import os

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(_PROJECT_ROOT)                      # .env y heshma.db siempre en el directorio del proyecto
sys.path.insert(0, _PROJECT_ROOT)

from app import create_app

application = create_app()
