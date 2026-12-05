#!/bin/sh
# Arranque del contenedor: aplica migraciones pendientes y levanta la API.
# `exec` deja a uvicorn como PID 1, así recibe el SIGTERM de `docker stop`
# y cierra limpio en vez de morir a los 10 s.
#   --no-access-log: el access log lo escribe la app en JSON, con correlation_id (0.12.0).
#   --timeout-graceful-shutdown 30: al apagar espera hasta 30 s a las peticiones en curso
#     (p. ej. una recolección manual); compose le da 45 s antes del SIGKILL (stop_grace_period).
set -eu

alembic upgrade head
exec uvicorn applyops.main:crear_app --factory --host 0.0.0.0 --port 8000 --proxy-headers     --no-access-log --timeout-graceful-shutdown 30
