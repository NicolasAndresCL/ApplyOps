# Changelog

Todos los cambios relevantes de ApplyOps. Formato
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y
[versionado semántico](https://semver.org/lang/es/).

## [Sin publicar]

## [0.7.0] — 2026-12-01

Hito 4: **seguimiento de postulaciones**. Lo que pasa después de postular deja de vivir en la memoria y se
mide contra la meta de 5–10 postulaciones dirigidas por semana
([ADR 0004](docs/adr/0004-seguimiento-de-postulaciones.md)).

### Añadido
- (minor) **Postulaciones** (`domain/postulaciones.py`): siete estados (guardada → postulada → entrevista →
  oferta → aceptada, más rechazada y retirada) con transiciones explícitas, historial de eventos y notas
  (las rondas de entrevista se anotan). Al crearla se guarda una **foto de la oferta** (título, empresa,
  URL), sin FK: sobrevive si la oferta vence. Una postulación por oferta.
- (minor) **Recordatorio de seguimiento en la app**: en postulada, entrevista u oferta, tras **7 días** sin
  actividad «toca seguimiento»; anotar reinicia el plazo. Nada se envía (ADR 0001).
- (minor) **Resumen semanal** por eventos del historial, de lunes a lunes en `America/Santiago`:
  postuladas contra la meta, entrevistas, ofertas, rechazos, pendientes de seguimiento y **tasa de
  respuesta** (`null` sin datos, no 0 %).
- (minor) API: `POST/GET /postulaciones` (filtros `estado` y `seguimiento`),
  `GET /postulaciones/resumen-semanal?semana=`, `GET/DELETE /postulaciones/{id}`,
  `POST /postulaciones/{id}/estado`, `POST /postulaciones/{id}/notas` y `GET /ofertas/{clave}/postulacion`.
  Errores `postulacion_invalida` (422), `postulacion_no_encontrada` (404) y `postulacion_duplicada` (409).
- (minor) UI **Postulaciones** (`/postulaciones`, `/postulacion/{id}`): resumen de la semana, filtros, insignia
  «Toca seguimiento», avance de estado, notas, historial y borrado; botón «Seguir postulación» / «Ver
  postulación» en el detalle de la oferta.
- Migración `0005` (expand): tabla `postulaciones` con `UNIQUE(oferta_clave)`.
- Dependencia `tzdata`: Windows y la imagen slim no traen la base de zonas horarias.

## [0.6.0] — 2026-11-29

Cotizador del módulo Servicios y una tanda de pendientes de robustez.

### Añadido
- (minor) **Cotizador**: `cotizar(catalogo, seleccion)` puro con líneas explicadas, descuento (0–30 %),
  hitos de pago (la última cuota absorbe el redondeo), horas estimadas, **tarifa efectiva** en el peor caso
  con aviso bajo el mínimo, mensual y valor del primer año.
- (minor) **Catálogo** en `perfil/catalogo_servicios.yaml` (variable `CATALOGO_SERVICIOS_PATH`), con
  `.example` versionado: paquetes MVP/Esencial/Profesional/A medida, extras a USD 45/h y planes de
  mantención Básico/Estándar/Pro.
- (minor) API: `GET /catalogo`, `POST /cotizaciones/simular`, `PUT/GET /oportunidades/{id}/cotizacion` y
  `GET /oportunidades/{id}/propuesta` (Markdown). Errores `cotizacion_invalida` (422) y
  `cotizacion_no_guardada` (404). La oportunidad expone su `seleccion`.
- (minor) UI **Cotizador** (`/cotizador`, `/cotizador/{id}`): cálculo en vivo, guardado en la oportunidad
  (fija su monto) y propuesta copiable; botón «Cotizar» en el detalle de la oportunidad.
- Migración `0004` (expand): columna `cotizacion` en `oportunidades`.

### Corregido
- (patch) **Sueldo con un solo extremo publicado**: «hasta USD 3.000» recibía el componente completo como si
  el piso fuera 3.000. Ahora el extremo que falta es desconocido: bajo tu mínimo vale 0, y si no, la mitad
  («piso no publicado»); «desde USD X» bajo tu mínimo vale la mitad («tope no publicado»).
- (patch) **El 500 inesperado conserva el `X-Correlation-ID`** en la respuesta y en el log del error (el
  handler de `Exception` corría fuera del middleware, con el id ya reseteado).
- (patch) **Timeouts de base de datos**: las migraciones usan el mismo motor que la app (con
  `connect_timeout`: `alembic upgrade` ya no se cuelga con la base inalcanzable) y la app suma
  `statement_timeout` de 15 s por consulta en PostgreSQL.

## [0.5.0] — 2026-11-29

Primer paso del módulo **Servicios**: ApplyOps sirve también para vender apps llave en mano con
mantención, empezando por el embudo comercial.

### Añadido
- (minor) **Embudo comercial**: prospectos (empresa, canal, contacto comercial) y oportunidades que avanzan
  por etapas (identificado → contactado → reunión → propuesta → ganado o perdido; se puede saltar la
  reunión). Cada paso queda en el historial con su nota; perder exige motivo; ganado y perdido son
  terminales.
- (minor) API: `GET/POST /prospectos`, `DELETE /prospectos/{id}` (borrado real con sus oportunidades),
  `GET/POST /oportunidades`, `GET /oportunidades/{id}` y `PATCH /oportunidades/{id}/etapa`. La salida trae
  `siguientes`, así la UI no repite las reglas. Errores nuevos: `prospecto_no_encontrado`,
  `oportunidad_no_encontrada` (404), `prospecto_invalido` (422) y `transicion_invalida` (409).
- (minor) UI **Embudo**: kanban por etapa, formulario para abrir prospecto y oportunidad, detalle con
  botones de avance, historial y borrado del prospecto.
- Migración `0003` (expand): tablas `prospectos` y `oportunidades` (historial en JSON).

### Cambiado
- `pildora`, `tarjeta_error` y `Marcar` pasan de `vistas.py` a `ui/comunes.py`, compartidos con el embudo.

### Documentación
- ADR 0003: el módulo Servicios no envía mensajes, propuestas ni postulaciones por su cuenta;
  oportunidades solo de APIs públicas o carga manual; datos mínimos del prospecto y nada fuera de
  localhost sin autenticación. README con endpoints, errores, vista y hoja de ruta del módulo.

## [0.4.0] — 2026-11-25

Filtro por idioma y tema Cian, a partir de la primera prueba de la UI con datos reales.

### Añadido
- (minor) **Filtro por idioma** en la bandeja y en `GET /ofertas?idioma=` (`es`, `en`, `pt` o `no_indica`
  para las que no lo publican). La bandeja suma la columna Idioma y el detalle, su píldora; con el filtro
  puesto y sin resultados, la bandeja lo dice en vez de sugerir recolectar.
- (minor) **Tema 💠 Cian**, con la paleta del portafolio (`#22D3EE` sobre azul noche): fondo aurora,
  degradado cian → índigo → magenta en marca, títulos y menú activo, y glow en las tarjetas. Sin imágenes.

### Cambiado
- `GET /ofertas` devuelve `idioma` en cada oferta (antes solo el detalle). Campo nuevo: compatible.

### Corregido
Revisión automática (Sourcery) del PR #6:
- **Una respuesta vieja ya no pisa el filtro actual**: si cambias un filtro antes de que llegue la
  respuesta anterior, la bandeja solo pinta la del último pedido.
- **El aviso de bandeja vacía ya no culpa al idioma** cuando la lista la vacía otro filtro: dice
  «Ninguna oferta calza con los filtros» y sugiere qué cambiar.
- `FiltroOfertas` rechaza un idioma no soportado al construirse (antes devolvía una lista vacía) e
  `idioma` va al final de su firma y de `ClienteApi.listar_ofertas`, sin correr la posición de `limite`.

## [0.3.1] — 2026-11-25

Correcciones de la revisión automática (Sourcery) del PR #3.

### Corregido
- **Las ofertas cerradas ya no quedan en la bandeja**: tras una recolección completa de una fuente, sus
  ofertas que ya no vienen se marcan vencidas (`vencida_en`, migración `0002`) y dejan de listarse; si
  reaparecen, vuelven. Solo se vence si la respuesta está completa: sin consultas caídas, sin corte
  por el tope de páginas y sin ofertas omitidas (cada fuente lo declara en `ResultadoBusqueda`). Las
  cargadas a mano no vencen. `GET /ofertas?incluir_vencidas=true` las muestra y
  el detalle en la UI avisa que la oferta probablemente se cerró.
- **Una consulta que falla ya no descarta las demás de la misma fuente**: se guarda lo que respondió y la
  fuente se informa como degradada (en ese caso no se vence nada, porque la lista está incompleta).
- **Get on Board**: un `meta` mal formado degrada la consulta en vez de abortar la recolección, y una
  oferta con título nulo o `company` con otra forma se omite (o queda como «desconocida») sin tumbar la
  página.
- **Reintentos**: se reintenta cualquier 5xx (antes solo 500/502/503/504) y se respeta `Retry-After` en
  429/503, con tope de 60 s.
- **Errores**: un error de dominio sin código HTTP ya no devuelve su mensaje interno en el 500; los 404 y
  405 de rutas usan el contrato `{"error": …}` (`ruta_no_encontrada`, `metodo_no_permitido`, con su
  cabecera `Allow`), y un 5xx lanzado como `HTTPException` tampoco expone su detalle.
- **Docker Compose** pasa a la API `HTTP_TIMEOUT_SEGUNDOS`, `HTTP_REINTENTOS`, `GETONBOARD_URL_BASE` y
  `GETONBOARD_MAX_PAGINAS`: configurarlas en `.env` antes no tenía efecto.
- **Perfil**: se rechazan pesos negativos aunque sumen 100.

### Dependencias
- `actions/checkout` 5 → 7 y `actions/setup-python` 6 → 7 en los workflows (Dependabot #1 y #2).

## [0.3.0] — 2026-11-25

### Añadido
- **Interfaz web con NiceGUI 4**, en un proceso aparte que consume la API por HTTP (servicio `ui` en
  Docker Compose, puerto 8080):
  - **Bandeja** priorizada con color por tramo, filtro de puntaje mínimo, «Ver descartadas» y
    **Recolectar ahora**.
  - **Detalle** con el desglose del puntaje por componente y **Abrir la oferta para postular** (el clic
    final sigue siendo humano).
  - **Cargar oferta** a mano para portales sin API (LinkedIn, Indeed, Laborum).
  - **Ajustes**: tema recordado por navegador y estado de la API y de la base.
  - Si la API no responde, cada vista lo muestra con **Reintentar**.
- **Temas copiados de Jaime**: Mugiwara y Gear 5 (Luffy), Esmeralda (Zoro) y Shingeki (Eren), con sus
  paletas, cristal, tipografías, figura y emblema del personaje, y efectos (Haki del Rey, rayo y vapor del
  titán). Cambian en vivo, sin recargar.
- `scripts/importar_temas_jaime.ps1`: copia desde Jaime las imágenes de los temas a `assets/temas/`
  (en `.gitignore`: tienen derechos de autor).
- `POST /ofertas`: alta manual de una oferta, puntuada al guardar. La clave sale de la URL sin
  parámetros de rastreo, así la misma oferta copiada dos veces se actualiza en vez de duplicarse.
- El job de build del CI y `ci_local.ps1` verifican que la UI arranca y responde.

### Cambiado
- Los errores de validación (422) usan el contrato único `{"error": {"codigo": "entrada_invalida", …}}`
  en lugar del `{"detail": […]}` de FastAPI.
- La imagen Docker crea `/app/.nicegui` con permisos del usuario no-root.

## [0.2.0] — 2026-11-25

### Añadido
- **Recolección desde Get on Board** (API pública v0): paginación con tope, deduplicación entre
  consultas e idempotencia por clave natural `fuente:id_externo`.
- **Scoring explicable** de 0 a 100 en cinco componentes (stack, modalidad, sueldo, seniority, idioma)
  con desglose legible y descartes (palabra excluida en el título, híbrido/presencial/remoto local
  fuera de los países aceptados). El dato desconocido no vale cero: sueldo o seniority sin publicar
  reciben la mitad del componente.
- Criterios de búsqueda en `perfil/busqueda.yaml` validados con Pydantic al arrancar
  (`busqueda.example.yaml` versionado como respaldo).
- Persistencia en PostgreSQL con SQLAlchemy 2 y migración Alembic `0001` (tabla `ofertas`).
- API: `GET /ofertas` (bandeja priorizada con filtros), `GET /ofertas/{clave}` (detalle con desglose),
  `POST /recolecciones` (recolección manual con resumen por fuente) y `GET /ready` (503 si la base no
  responde).
- Cliente HTTP resiliente: timeout, reintentos con backoff exponencial y jitter solo ante 429/5xx/red,
  y `FuenteNoDisponibleError` tipado; la recolección degrada la fuente caída y sigue con las demás.
- Recolección programada opcional (`RECOLECCION_INTERVALO_HORAS`) gestionada por el `lifespan`.
- Logs JSON a stdout con `correlation_id` por request (cabecera `X-Correlation-ID`) y por ciclo.
- Contrato de errores único `{"error": {"codigo", "mensaje"}}` (404, 409, 500 sin stack).
- ADR 0002 (scoring explicable) y runbook `fuente-sin-datos`.

### Corregido
- `connect_timeout` de 5 s hacia PostgreSQL: sin él, `/ready` tardaba 130 s en responder con la base
  caída en lugar de devolver 503.
- `countries: ["Remote"]` de Get on Board ya no se interpreta como país: descartaba 62 de 239 ofertas
  reales. En `remote_local` el país exigido se toma de `location_tenants`.

### Cambiado
- La app se levanta con `uvicorn applyops.main:crear_app --factory`: importar `main` ya no lee el
  entorno.
- Puertos del host configurables en Docker Compose (`DB_PUERTO_HOST`, por defecto 5433, para no chocar
  con un PostgreSQL local; `API_PUERTO_HOST`, por defecto 8000).

## [0.1.0] — 2026-11-25

### Añadido
- Esqueleto hexagonal (`domain/`, `application/`, `adapters/`, `infra/`) con FastAPI y
  endpoint `/health`.
- CI en GitHub Actions (lint → tipos → tests → build de la imagen Docker), Dependabot,
  plantillas de issue y PR y workflow de release por tag.
- Dockerfile multi-stage no-root y `docker-compose.yml` con PostgreSQL 16.
- ADR 0001: fuentes legítimas y clic de postular humano.
