# Runbook — la API responde con errores 5xx

**SLO:** menos del 1 % de las respuestas con 5xx en 30 días. La alerta `ApplyOpsErrores5xx` dispara antes de
agotarlo: más del 5 % en 15 minutos, durante 10 minutos, y con al menos 3 errores en la ventana (con poco tráfico,
un solo 500 sería el 33 %).

## Qué significa

La métrica es `applyops_http_peticiones_total{estado=~"5.."}`, etiquetada por la PLANTILLA de ruta
(`/ofertas/{clave}`), nunca por la URL concreta. Un 500 inesperado deja en el log una línea `ERROR` con el
`correlation_id` y la traza; la respuesta al cliente es `{"error": {"codigo": "error_interno", ...}}` con el mismo id
en la cabecera `X-Correlation-ID`.

Los 503 de `/ready` también cuentan: si la base no responde, la mayoría de las rutas fallan a la vez.

## Cómo diagnosticar

1. **Qué rutas fallan** (en Prometheus):

   ```promql
   sum by (ruta, estado) (rate(applyops_http_peticiones_total{job="applyops", estado=~"5.."}[15m]))
   ```

   Agrupa la tasa de errores por ruta y código. Una sola ruta = un bug en ese caso de uso; todas = la base o un
   recurso compartido.

2. **La traza del error** en el log, filtrando por nivel:

   ```bash
   docker compose logs api --since 30m --no-log-prefix | grep '"nivel": "ERROR"'
   ```

   - `--since 30m`: solo los últimos 30 minutos.
   - `grep '"nivel": "ERROR"'`: deja las líneas JSON de nivel ERROR, que traen `correlation_id` y la `excepcion`.

3. **¿La base?**

   ```bash
   curl -s http://127.0.0.1:8000/ready
   ```

   `/ready` es público: no necesita token. `{"estado": "ok", "base_de_datos": true}` = la base responde;
   `"degradado"` con `"base_de_datos": false` (y código 503) = la base está caída o saturada: revisar
   `docker compose logs db --tail 50`.

## Cómo mitigar

- Base caída o saturada: ver [api-caida.md](api-caida.md) y el estado de `db`. El `statement_timeout` (15 s) corta
  las consultas trabadas: muchos `canceling statement due to statement timeout` apuntan a bloqueos.
- Bug en una ruta: volver a la versión anterior de la imagen mientras se corrige, con un test que reproduzca el
  error (el `correlation_id` lleva directo a la traza).
