# Runbook — la API responde 401 o 429

**SLO:** las peticiones legítimas (UI, n8n, Prometheus) no reciben 401 ni 429; las recolecciones programadas no
pasan por estos límites (no son peticiones HTTP).

## Qué significa

| Respuesta | `codigo` | Significa |
|---|---|---|
| 401 | `no_autenticado` | La API tiene `API_TOKEN` y la petición no trae `Authorization: Bearer <token>`, o trae otro. |
| 429 | `limite_frecuencia` | Se agotó el cupo por hora de una ruta cara (recolecciones o generación del CV). `Retry-After` dice cuántos segundos faltan. |

En el log JSON de la API aparecen como `Petición sin token válido` (con `ruta` y `metodo`, nunca la cabecera) o
`Límite de frecuencia alcanzado` (con `regla` y `reintentar_en_s`).

## Cómo diagnosticar

1. **¿Quién falla?** Buscar las líneas del access log con estado 401 o 429 y su `correlation_id`:

   ```bash
   docker compose logs api --no-log-prefix | grep -E '"estado": (401|429)'
   ```

   `docker compose logs api` muestra la salida del contenedor `api`; `--no-log-prefix` quita el nombre del servicio
   al inicio de cada línea para que quede el JSON solo; `grep -E` filtra con una expresión regular extendida
   (`(401|429)` = cualquiera de los dos). Si no sale nada, el problema no está en la API.
2. **401 en la UI**: la UI y la API deben tener el mismo `API_TOKEN`. Comparar sin imprimir el valor:

   ```bash
   docker compose exec api sh -c 'printf %s "$API_TOKEN" | sha256sum'
   ```

   `exec` corre el comando dentro del contenedor ya levantado; `sh -c '…'` hace que `$API_TOKEN` se lea dentro del
   contenedor (no en tu terminal); `printf %s` lo escribe sin salto de línea y `sha256sum` muestra solo su huella.
   Repetirlo con `ui` en lugar de `api`: las dos huellas deben ser iguales. Si difieren, el `.env` cambió y solo se
   reinició uno de los dos.
3. **401 en n8n o Prometheus**: revisar la credencial del flujo o el `authorization` del `scrape_config`; deben
   llevar `Bearer` y el token actual (tras una rotación se olvidan).
4. **429**: ver la `regla`. Si es `recoleccion_*`, ¿hay un flujo o un script que llama `POST /recolecciones` en
   bucle? Si es `generar_documentos`, ¿alguien hizo clic muchas veces?

## Cómo mitigar

- **Token distinto**: dejar el mismo valor en `.env` y recrear ambos servicios
  (`docker compose up -d api ui`: `up -d` recrea en segundo plano los contenedores cuya configuración cambió).
- **Rotar un token filtrado**: generar uno nuevo con
  `python -c "import secrets; print(secrets.token_urlsafe(32))"`, ponerlo en `.env`, `docker compose up -d api ui`, y
  actualizarlo en n8n y Prometheus. Los clientes viejos reciben 401 desde ese momento.
- **429 legítimo** (p. ej. pruebas): esperar lo que dice `Retry-After`, o subir el cupo en
  `LIMITE_RECOLECCIONES_POR_HORA` / `LIMITE_DOCUMENTOS_POR_HORA` y reiniciar la API (el reinicio también vacía las
  ventanas). No dejar `0` (sin límite) en un despliegue expuesto.
- **Un bucle** que agota el cupo: detener el flujo que llama; el límite ya está protegiendo a las fuentes.
