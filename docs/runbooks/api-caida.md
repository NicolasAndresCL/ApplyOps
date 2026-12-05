# Runbook — la API no responde a Prometheus

**SLO:** la API responde `GET /metrics` el 99 % del tiempo en una ventana de 30 días.

## Qué significa

| Alerta | Dispara cuando |
|---|---|
| `ApplyOpsCaida` | `up{job="applyops"}` vale 0 durante 5 minutos: Prometheus intenta raspar y no obtiene respuesta válida. |
| `ApplyOpsSinMetricas` | No existe ninguna serie `up{job="applyops"}` en 15 minutos: Prometheus ni siquiera lo intenta. |

`up = 0` cubre tanto una API caída como un `/metrics` que responde 401 (token mal configurado en Prometheus): las dos
cosas se ven igual desde afuera.

## Cómo diagnosticar

1. **¿Está vivo el contenedor?**

   ```bash
   docker compose ps
   ```

   Lista los servicios del proyecto con su estado. Se espera `api` en `running (healthy)`. Si sale `restarting` o
   `exited`, la app se cae al arrancar: ir al paso 2.

2. **Por qué se cae:**

   ```bash
   docker compose logs api --tail 100 --no-log-prefix
   ```

   - `--tail 100`: solo las últimas 100 líneas.
   - `--no-log-prefix`: sin el nombre del contenedor delante, así cada línea es JSON puro.
   - Causas típicas: `API_EXIGIR_TOKEN=true` sin `API_TOKEN` (no arranca a propósito), la base no responde
     (`/ready` en 503), o una migración que falló al arrancar.

3. **¿Responde por dentro?**

   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $API_TOKEN" http://127.0.0.1:8000/metrics
   ```

   - `-o /dev/null`: descarta el cuerpo.
   - `-w "%{http_code}\n"`: imprime solo el código HTTP.
   - `200` = la API está bien y el problema está entre Prometheus y la API (red, `scrape_configs`, token de
     Prometheus). `401` = el token de Prometheus no es el de la API. Sin respuesta = la API está caída.

4. **`ApplyOpsSinMetricas`:** revisar que `prometheus.yml` tenga el job `applyops` con la URL y el
   `authorization` correctos, y recargar Prometheus.

## Cómo mitigar

- Contenedor caído por un error de configuración: corregir el `.env` y `docker compose up -d api`.
- La base no responde: ver el estado de `db` (`docker compose ps db`) antes de reiniciar la API; reiniciar la API no
  arregla una base caída.
- Si una versión nueva no arranca, volver a la anterior: fijar la etiqueta previa de
  `ghcr.io/nicolasandrescl/applyops` y `docker compose up -d`. Las migraciones solo agregan (expand): la versión
  anterior sigue funcionando sobre el esquema nuevo.
