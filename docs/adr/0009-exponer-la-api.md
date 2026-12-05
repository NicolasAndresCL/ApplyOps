# ADR 0009 — Exponer la API: token, límites de frecuencia, métricas y aviso diario por pull

- **Estado:** aceptada
- **Fecha:** 2026-12-04

## Contexto

El hito 6 lleva ApplyOps al VPS (Traefik, respaldos y aviso diario por Telegram vía n8n). El VPS actual tiene
~1,5 GiB libres y aún no se decide si se libera memoria o se usa el VPS nuevo del plan de negocio: el despliegue
está bloqueado. Lo que la app necesita para salir de `127.0.0.1` no depende de esa decisión, y hasta ahora la
regla era «nada fuera de localhost sin auth» (ADR 0003) sin ningún mecanismo que la hiciera cumplir. Hubo que
decidir:

1. **Cómo se autentica** quien llama a la API (la UI, n8n, Prometheus), con un solo usuario.
2. **Cómo se frena** a un bucle o a un clic repetido en las rutas que castigan a las fuentes o cuestan dinero.
3. **Qué se mide** para alertar, y cómo se registra cada petición.
4. **Cómo llega el aviso diario** a Telegram sin que la app contacte a nadie (ADR 0001, 0003 y 0004).
5. Qué pasa con una recolección en curso **al apagar** (un despliegue reinicia el contenedor).

## Decisión

- **Token Bearer estático** (`API_TOKEN`, ≥ 32 caracteres, `SecretStr`), comparado con `secrets.compare_digest`.
  Toda ruta salvo `/health` y `/ready` lo exige; esas dos quedan públicas porque el healthcheck de Docker y Traefik
  no llevan cabeceras y no devuelven datos. `/metrics` sí lo exige. La documentación (`/docs`, `/openapi.json`) es
  pública —el código del repo ya lo es— y declara el esquema Bearer para que Swagger pueda autorizar. Sin token configurado la API no pide
  nada y lo avisa en el log; `API_EXIGIR_TOKEN=true` hace que **no arranque** sin token, para que un despliegue mal
  configurado falle al desplegar y no quede abierto. La UI usa el mismo token desde el servidor: nunca llega al
  navegador. Descartado OAuth/OIDC: un solo usuario y tres clientes máquina no lo justifican; la UI se protegerá en
  Traefik (basic auth o forward auth) cuando se despliegue.
- **Límite de frecuencia en la app**, por regla y no por IP (un solo dueño), con ventana deslizante de una hora en
  memoria: recolectar ofertas y recolectar oportunidades (6 por hora cada una) y generar CV y carta (20 por hora,
  porque cada una puede costar una llamada a Claude). Las reglas son una tabla declarativa (`RUTAS_LIMITADAS`) y el
  cupo sale de la configuración. Responde 429 `limite_frecuencia` con `Retry-After`. El middleware va **después**
  del token: un anónimo no gasta el cupo del dueño. Traefik podrá sumar un límite general por IP; este cubre lo
  específico de la app.
- **Observabilidad**: `GET /metrics` en formato Prometheus con un registro propio por app. Peticiones y latencia por
  **plantilla** de ruta (`/ofertas/{clave}`, no un label por id) y, por fuente, el momento del último ciclo, si
  terminó con error, cuántas trajo y el estado del circuito, leídos del estado de los casos de uso en cada scrape
  (no se duplica estado). Con eso se alerta por síntoma: dato viejo
  (`time() - applyops_fuente_ultimo_ciclo_timestamp_seconds > 2 intervalos`) y tasa de 5xx. El access log de
  uvicorn (texto plano, sin `correlation_id`) se reemplaza por una línea JSON propia por petición; las sondas van
  en DEBUG.
- **Aviso diario por pull**: `GET /avisos/diario` arma el resumen (ofertas y licitaciones nuevas en la ventana,
  sobre un umbral, y postulaciones que tocan seguimiento) con un `texto` plano y `hay_novedades`. Un flujo de n8n lo
  consulta cada mañana con el token y, si hay novedades, lo manda por Telegram con la credencial del bot, que vive
  solo en n8n. ApplyOps no envía mensajes: el ADR 0004 dejó el aviso externo para este hito y así se cumple sin
  romper el ADR 0003.
- **Drenaje al apagar**: la recolección programada corre protegida (`asyncio.shield`); al cancelarla se espera hasta
  `APAGADO_DRENAJE_SEGUNDOS` (30) a que termine antes de cerrar el cliente HTTP y el motor. Uvicorn espera 30 s a las
  peticiones en curso (`--timeout-graceful-shutdown`); después el `lifespan` espera en paralelo, con un solo tope, a las
  tareas programadas y a cualquier recolección en curso (también una manual, por el candado de cada recolector). Si algo
  no termina, no cierra el cliente HTTP ni el motor: el proceso sale igual. Compose da 75 s antes del SIGKILL.

## Consecuencias

- La API ya puede ponerse detrás de Traefik sin cambios de código: falta la parte del VPS (Traefik con TLS y
  protección de la UI, respaldos de PostgreSQL, el flujo de n8n y Prometheus o el agente que lea `/metrics`).
- Los límites y el último estado de cada fuente viven en memoria: un reinicio los vacía. Con una instancia basta;
  con varias réplicas habría que moverlos a Traefik o a una base compartida (anotado en `pendientes.md`).
- Rotar el token es cambiar `API_TOKEN` y reiniciar API y UI, y actualizarlo en n8n y Prometheus. Un token filtrado
  da acceso total: no hay roles. Aceptable para un solo usuario.
- `crear_app` recibe sus opciones en un `OpcionesApi` (intervalos, token, cupos, drenaje) en lugar de argumentos
  sueltos.
- Fuera de alcance: usuarios y roles, auditoría de accesos y límites persistentes.
