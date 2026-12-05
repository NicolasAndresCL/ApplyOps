# Changelog

Todos los cambios relevantes de ApplyOps. Formato
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y
[versionado semántico](https://semver.org/lang/es/).

## [Sin publicar]

## [0.15.0] — 2026-12-05

### Añadido

- **Idioma inferido** ([ADR 0011](docs/adr/0011-idioma-inferido.md)): cuando la fuente no publica el idioma que pide
  la oferta (853 de 949 vigentes), ApplyOps lo deduce del texto: en qué está escrita y si exige otro idioma («inglés
  B2 excluyente» pide inglés; «inglés deseable» o de lectura técnica, no). Ante la duda responde «no indica». Queda
  marcado (`idioma_inferido` en la API, «Inglés (inferido)» en la UI y en el desglose del puntaje) y lo publicado
  por la fuente siempre manda. Medido contra 96 ofertas de Get on Board con idioma publicado: 90 coincidencias.
  Las negaciones no cuentan como requisito («no excluyente», «no se requiere», «not required») y un requisito escrito
  en inglés dentro de un texto en español («Fluent English») sí (revisión Sourcery, PR #28). El filtro «no indica»
  deja las que ni publican ni permiten inferir el idioma.
- Migración **0010**: columna `ofertas.idioma_inferido` y relleno de lo ya recolectado con la misma función.
- **Respaldos de la base** (`deploy/respaldos/`): `respaldar.sh` (`pg_dump` custom verificado con `pg_restore --list`,
  `.sha256`, permisos 600, nombre único por corrida, rotación y métrica para node_exporter en una carpeta aparte) y
  `restaurar.sh` (exige el checksum y `CONFIRMAR=si`; restaura en una base nueva y recién entonces intercambia los
  nombres, así la base queda idéntica al respaldo y la anterior se conserva como `<base>_antes_<fecha>`). Servicio
  `respaldo` en Compose, bajo un perfil. `scripts/probar_respaldo.sh` respalda con datos distintos, comprueba que la
  rotación conserve los más nuevos, agrega cambios posteriores, restaura encima y compara huellas en un PostgreSQL
  desechable; corre en el CI. Revisión de Sourcery en el PR #29 (14 hallazgos) incorporada antes del merge.
- **Alertas de Prometheus** (`deploy/prometheus/alertas.yml`): API caída o sin raspar, tasa de 5xx (con mínimo de
  errores), fuente con dato viejo (> 24 h), que nunca corrió, con error 12 h o con el circuito abierto, y respaldo
  viejo o inexistente. Tests de `promtool` (un caso que dispara y otro que no por alerta) en el CI.
- Runbooks nuevos: `api-caida`, `api-errores-5xx` y `respaldos` (respaldar, programar, restaurar y simulacro mensual);
  `fuente-sin-datos` suma sus cuatro alertas.

### Corregido

- **Re-puntuar ofertas al cambiar `busqueda.yaml`**: el perfil se lee al arrancar, y lo guardado conservaba el puntaje
  del perfil anterior hasta que su fuente lo volviera a traer; una fuente caída o parcial dejaba la bandeja mezclando
  dos perfiles (Sourcery, revisión tardía del PR #8). Ahora la API re-puntúa todas las ofertas vigentes al arrancar
  (en segundo plano, con reintentos si la base aún no responde) y al final de cada recolección, sin tope y escribiendo
  solo las que cambiaron. Solo cambia el puntaje: fechas, vencimiento y grupo quedan intactos. Mismo diseño que las
  oportunidades en la 0.14.0.
- **El primer ciclo programado ya no se omite al arrancar** (Sourcery, PR #27): el re-puntaje del arranque y la
  recolección periódica eran tareas paralelas, y si el re-puntaje tomaba el candado primero el ciclo se omitía hasta
  el intervalo siguiente (horas sin recolectar). Ahora van en la misma tarea y en orden. Si una recolección manual
  tiene el candado, el re-puntaje espera a que lo suelte y reintenta, aunque esa recolección falle antes de su
  propio re-puntaje. Afectaba también a las oportunidades desde la 0.14.0.

## [0.14.1] — 2026-12-05

Arreglos de la revisión tardía de Sourcery sobre el PR #8, que se había mergeado sin revisar.

### Corregido

- `DATABASE_URL` con `?options=…` (por ejemplo un `search_path`) ya no pierde esas opciones: el tope de consulta se
  suma a ellas en vez de pisarlas (Sourcery, revisión tardía del PR #8).
- Una oferta «desde USD X» con un perfil sin sueldo mínimo decía «sobre tu mínimo»; ahora dice «(sin mínimo
  definido)», como los demás casos sin mínimo. El puntaje no cambia.

## [0.14.0] — 2026-12-05

La imagen de la app se publica sola con cada tag en GHCR, verificada y sin datos personales: el despliegue en el VPS
ya tiene de dónde bajarla. El puntaje de licitaciones pasa a mirar el título y deja de mezclar puntajes viejos con
nuevos. Dependabot deja de proponer saltos de Python solo en la imagen.

### Añadido

- Workflow `imagen.yml`: al empujar el tag `vX.Y.Z` publica `ghcr.io/nicolasandrescl/applyops:X.Y.Z` (la versión
  exacta que despliega el overlay `vps`, sin `latest`, solo `linux/amd64`). Un único build se sube por digest sin
  etiqueta; ese digest se baja y se verifica (versión del tag, ningún perfil real ni `.env` a ninguna profundidad, no
  root) y recién entonces recibe la etiqueta: se publica exactamente lo verificado, con procedencia y SBOM. Las
  etiquetas son inmutables (si `X.Y.Z` ya existe, falla) y con `push` se construye el commit del evento. Con
  `workflow_dispatch` publica la imagen de un tag anterior (p. ej. `v0.13.0`).

### Cambiado

- Dependabot ya no propone subir el Python de la imagen Docker de versión menor o mayor (3.14 → 3.15): esa
  subida se hace como migración completa (pyproject, CI, Jenkinsfile, venv y Dockerfile juntos). Se cerró el PR
  #12, que cambiaba solo el Dockerfile y habría dejado producción en una versión que los tests no prueban.
- El Dockerfile fija el parche de Python (`python:3.14.10-slim`, antes `3.14-slim`): un host con la etiqueta flotante
  en caché la reutilizaba sin bajar los parches de seguridad. Ahora cada parche nuevo llega como PR de Dependabot.
- Puntaje de oportunidades: una palabra clave en el **título** pesa `multiplicador_titulo` veces más que en la
  descripción (×2 por defecto, configurable en `perfil/oportunidades.yaml`). Antes contaba igual, y el encargo que
  listaba más tecnologías en la descripción ganaba aunque no fuera de lo que se busca: con criterios reales, un .NET
  + React le ganaba a «AI Automation Engineer». Cada palabra cuenta una vez y el desglose dice dónde apareció
  («En el título (×2): … · En la descripción: …»), con tope ×10.

### Corregido

- Las oportunidades guardadas ya no quedan con puntajes viejos: al final de cada recolección se vuelven a puntuar,
  con los criterios y el día actuales, las vigentes que el ciclo no trajo (una fuente parcial, caída o sin
  configurar las dejaba con el puntaje de otros criterios mezclado en el ranking), y la API re-puntúa todo lo
  vigente al arrancar, que es cuando lee `oportunidades.yaml`. Solo se reescribe el puntaje de las que cambiaron:
  fechas, vencimiento y vínculo con el embudo quedan intactos. De paso, el componente «plazo» ya no envejece.
  Re-puntuar recorre todas las vigentes (sin tope), corre al arrancar en segundo plano con reintentos si la base
  aún no responde, y si falla al final de una recolección no la convierte en fallida. El título se puntúa sobre los
  500 caracteres que se guardan, para que recolectar y re-puntuar vean el mismo texto.
- `.dockerignore`: el perfil real (`busqueda.yaml`, `oportunidades.yaml`, `empresas_objetivo.yaml`) entraba en
  las imágenes construidas en local, aunque Compose lo monta aparte y la guía de Kubernetes enseñaba a subir esa
  imagen a un registro. Ahora solo entran los `*.example.yaml` de `perfil/` (también en subcarpetas) y ningún `.env`.

## [0.13.0] — 2026-12-05

Infraestructura como código para el hito 6 ([ADR 0010](docs/adr/0010-infraestructura-como-codigo.md)): el despliegue
en Kubernetes probado en un k3s real, la protección de `main` en Terraform y el pipeline en Jenkins. En la app, tres
correcciones (orden de las licitaciones empatadas, regiones remotas que incluyen a Chile y tests de UI estables con
carga). Compose sigue siendo el entorno local.

### Añadido
- (minor) **Despliegue en Kubernetes** (`deploy/k8s/`, Kustomize): base con PostgreSQL (StatefulSet), API y UI, más
  overlays `local` (k3s en Docker) y `vps` (k3s del VPS: Ingress de Traefik con TLS, `API_EXIGIR_TOKEN=true`, perfil
  real como Secret creado fuera de git). Una réplica con `Recreate` porque las migraciones corren al arrancar;
  probes `/health` y `/ready`, PSA `restricted`, no-root, raíz de solo lectura y NetworkPolicy de mínimo acceso.
  En el VPS la UI va detrás de un `basicAuth` de Traefik (la API ya exige su token).
  `scripts/k8s_probar.sh` lo prueba de punta a punta en un k3s efímero (también el `basicAuth`) y lo borra al
  terminar.
- (minor) **Protección de `main` en Terraform** (`infra/terraform/github/`): un ruleset con PR obligatorio, los 4
  checks del CI emitidos por GitHub Actions, solo squash, sin force-push ni borrado, y salida de emergencia del admin
  solo vía PR. Se aplica a mano con el token del dueño (guía en su README).
- (minor) **Pipeline Jenkins** (`Jenkinsfile`) equivalente al CI, con agentes Docker efímeros, y un controller local
  reproducible en `infra/jenkins/` (JCasC, plugins con versión fijada, puerto 8090).
- (patch) **Job de CI «Infraestructura como código»**: `kustomize` + `kubeconform -strict` de los dos overlays y
  `terraform fmt`/`validate`/`tflint`, en paralelo con el lint.
- (patch) `tests/test_version.py` también exige que Kubernetes despliegue la imagen de la versión actual.

### Corregido
- (patch) **Tests de UI estables con la máquina ocupada**: `should_see` espera hasta ~3 s (antes 0,3 s) a que la vista
  se repinte tras una llamada a la API. `test_cerrar_con_motivo_y_seguir_anotando` fallaba ~2 de 5 corridas con builds
  de Docker en paralelo.
- (patch) **Licitaciones y encargos con el mismo puntaje salen por fecha**: a igual puntaje y cierre, la bandeja muestra
  primero la publicada más reciente (antes, por clave: casi al azar). Los encargos freelance de Get on Board no traen
  cierre ni monto y empataban mucho: 9 de 32 quedaron en 80 en la primera recolección real.
- (patch) **«AMER» y regiones compuestas cuentan como remotas para Chile**: «Remote, AMER» (Supabase), «North & South
  America» (Metabase) y «NAMER and LatAm» (ClickHouse) se clasificaban como `remoto_local` fuera de tus países y se
  descartaban. Un territorio con «and» o «&» cuenta si una de sus partes es una región que incluye a Chile; los nombres
  de país como «Trinidad and Tobago» no se parten, y «Remote and Europe» sigue limitada a Europa. Las ofertas ya
  guardadas se reclasifican en la siguiente recolección de su fuente.

## [0.12.0] — 2026-12-04

Hito 6, **la parte que no necesita el VPS**: lo que la API tiene que traer antes de salir de `127.0.0.1`
([ADR 0009](docs/adr/0009-exponer-la-api.md)). Traefik, respaldos y el flujo de n8n quedan para cuando haya VPS.

### Añadido
- (minor) **Token de acceso**: con `API_TOKEN` (≥ 32 caracteres) todo salvo `/health` y `/ready` exige
  `Authorization: Bearer …`; si falta o no coincide, 401 `no_autenticado` con `WWW-Authenticate: Bearer`. La
  comparación es en tiempo constante. `API_EXIGIR_TOKEN=true` impide arrancar sin token. La UI manda el mismo token
  desde el servidor.
- (minor) **Límites de frecuencia** por hora en `POST /recolecciones`, `POST /recolecciones/oportunidades`
  (`LIMITE_RECOLECCIONES_POR_HORA`, 6 cada una) y `POST /postulaciones/{id}/documentos` (`LIMITE_DOCUMENTOS_POR_HORA`,
  20): 429 `limite_frecuencia` con `Retry-After`.
- (minor) **`GET /metrics`** en formato Prometheus: peticiones y latencia por plantilla de ruta, estado de cada
  fuente de ofertas y de oportunidades (último ciclo, error, encontradas, circuito) y `applyops_info{version}`.
- (minor) **`GET /avisos/diario`**: ofertas y licitaciones nuevas sobre un umbral y postulaciones que tocan
  seguimiento, con `hay_novedades` y un `texto` plano listo para que n8n lo mande por Telegram. La app no envía nada.
- Variables `API_TOKEN`, `API_EXIGIR_TOKEN`, `LIMITE_RECOLECCIONES_POR_HORA`, `LIMITE_DOCUMENTOS_POR_HORA` y
  `APAGADO_DRENAJE_SEGUNDOS`; dependencia `prometheus-client`.
- Runbook `api-rechaza-peticiones` (401 y 429).
- La documentación (`/docs`, `/openapi.json`) es pública aun con token y declara el esquema Bearer («Authorize» en
  Swagger).

### Revisión del PR (Sourcery, PR #16), corregido antes de publicar
- El resumen diario filtra la ventana en la base antes del límite de lectura (las antiguas con más puntaje dejaban
  fuera a las nuevas), deja fuera las licitaciones cuyo cierre ya pasó, pone cada campo externo en una sola línea y
  solo enlaza URL `http(s)` (un título con saltos de línea podía falsificar el aviso), y sin novedades nombra la
  ventana pedida.
- Un ciclo de oportunidades `parcial` cuenta como error en `/metrics`.
- `OpcionesApi` con un solo cupo ya no tumba el arranque: el que falta queda sin límite.

### Cambiado
- (patch) **Access log en JSON** escrito por la app (método, plantilla de ruta, estado, duración y `correlation_id`);
  uvicorn corre con `--no-access-log` y sus propios logs pasan al formato JSON (sin su `color_message` con códigos
  ANSI). Las sondas van en DEBUG.
- (patch) `crear_app(contenedor, opciones)` recibe un `OpcionesApi` declarativo en lugar de dos intervalos sueltos.

### Corregido
- (patch) **Apagado durante una recolección programada**: el hilo seguía corriendo mientras se cerraban el cliente
  HTTP y el motor de la base. Ahora se espera hasta `APAGADO_DRENAJE_SEGUNDOS` a que termine; uvicorn espera 30 s a
  las peticiones en curso (`--timeout-graceful-shutdown`), el drenaje cubre también una recolección **manual** en curso y
  corre en paralelo, y Compose da 75 s antes del SIGKILL. Si algo no termina, no se cierran cliente ni base.

## [0.11.0] — 2026-12-02

Hito 5: **más fuentes de ofertas, deduplicación y circuit breaker**. Remotive, Himalayas y los job boards de
Greenhouse, Lever y Ashby de las empresas objetivo se suman a Get on Board; la misma vacante en varias fuentes se
muestra una vez ([ADR 0008](docs/adr/0008-mas-fuentes-y-dedupe.md)).

### Añadido
- (minor) **Remotive**: una descarga cada 6 horas como mínimo (su API pide máx. 4 al día), filtrada por consulta en
  el cliente; enlace y mención «Vía Remotive», como exigen sus condiciones.
- (minor) **Himalayas**: búsqueda por palabra clave con tope de páginas, «Vía Himalayas»; sus ofertas vencen según
  su `expiryDate`.
- (minor) **Empresas objetivo** en `perfil/empresas_objetivo.yaml` (gitignored; `.example` versionado) y fuentes
  **Greenhouse**, **Lever** y **Ashby** para ellas.
- (minor) **Deduplicación**: columna `grupo` (migración `0009`, rellena lo ya guardado); la bandeja muestra una
  oferta por grupo con «También en: …» y el detalle lista dónde más está publicada (`tambien_en` en la API).
- (minor) **Circuit breaker** por fuente (3 ciclos fallidos seguidos → 30 minutos sin consultarla).
- (minor) `GET /fuentes` y tarjeta **Fuentes** en Ajustes: habilitada, última recolección y estado del circuito.
- Variables `REMOTIVE_HABILITADA`, `REMOTIVE_INTERVALO_HORAS`, `HIMALAYAS_HABILITADA`, `HIMALAYAS_MAX_PAGINAS` y
  `EMPRESAS_OBJETIVO_PATH`.

## [0.10.0] — 2026-12-02

Servicios: **fuentes de oportunidades con puntaje explicable**. Licitaciones de Mercado Público (con ticket
personal opcional) y encargos freelance de Get on Board llegan a una bandeja propia, puntuadas de 0 a 100, y un clic
las lleva al embudo ([ADR 0007](docs/adr/0007-fuentes-de-oportunidades-y-scoring.md)).

### Añadido
- (minor) **Criterios** en `perfil/oportunidades.yaml` (gitignored; `perfil/oportunidades.example.yaml`
  versionado): palabras clave con peso y sinónimos, palabras excluidas, rango de montos por moneda, tipos de
  licitación permitidos, días mínimos de preparación, regiones y pesos.
- (minor) **Puntaje de oportunidades** (`domain/servicios/oportunidades_externas.py`): palabras 50, monto 25,
  plazo 15 y región 10; lo desconocido vale la mitad; descarte con motivo por palabra excluida o tipo no permitido.
- (minor) **Fuente Mercado Público**: listado de activas, prefiltro por nombre y detalle por código de a uno, con
  pausa y tope por ciclo; el error `10500` se reintenta. Sin `MERCADOPUBLICO_TICKET` queda «no configurada».
- (minor) **Fuente Get on Board freelance** (modalidad 3).
- (minor) Tabla `oportunidades_externas` (migración `0008`) y canal `mercado_publico` en el embudo.
- (minor) API: `GET /oportunidades-externas` (filtros por fuente, puntaje mínimo y descartadas),
  `GET /oportunidades-externas/fuentes`, `GET /oportunidades-externas/{clave}`,
  `POST /oportunidades-externas/{clave}/embudo` y `POST /recolecciones/oportunidades` (candado propio).
- (minor) UI: vista **Licitaciones** con estado de cada fuente, filtros, desglose del puntaje y botón
  «Llevar al embudo».
- Variables `PERFIL_OPORTUNIDADES_PATH`, `MERCADOPUBLICO_TICKET`, `MERCADOPUBLICO_MAX_DETALLES`,
  `MERCADOPUBLICO_PAUSA_MS` y `RECOLECCION_OPORTUNIDADES_INTERVALO_HORAS`.

### Seguridad
- El ticket es `SecretStr` y se redacta de logs, errores y URL guardadas (`redactar_url()`); los loggers de
  `httpx`/`httpcore` quedan en WARNING para que no escriban la URL con el ticket. No se guardan datos personales
  de los funcionarios compradores.

## [0.9.0] — 2026-12-01

Hito 3: **CV y carta adaptados a cada postulación**, en PDF y solo con hechos del perfil. Claude reordena y
redacta si hay API key; un validador rechaza lo inventado y, si algo falla, se usa la plantilla
([ADR 0006](docs/adr/0006-cv-y-carta-con-hechos-verificables.md)).

### Añadido
- (minor) **Perfil del CV** en `perfil/perfil.yaml` (gitignored; `perfil/perfil.example.yaml` versionado con datos
  ficticios): persona, resumen base, experiencias, proyectos, habilidades, formación, idiomas y certificaciones en
  español e inglés. Cada logro tiene un id, sus tecnologías y etiquetas.
- (minor) **Selección determinística** (`domain/cv.py`): elige entre 2 y 5 logros por experiencia según lo que pide
  la oferta, mantiene el orden cronológico de los trabajos, ordena los proyectos por relevancia (máximo 3) y pone
  primero las habilidades pedidas.
- (minor) **Redacción híbrida**: sin `ANTHROPIC_API_KEY`, plantilla en español o inglés que cita los logros
  literalmente; con la key, Claude (`claude-opus-5-5` por defecto, `CLAUDE_MODELO`) redacta el resumen y la carta
  con salida estructurada y cita los ids de los hechos. Al prompt no van el correo, el teléfono ni los enlaces.
- (minor) **Validador** (`domain/cv_redaccion.py`, `validar_redaccion()`): rechaza cifras y tecnologías que no
  estén en el perfil, ids inexistentes o ninguno, y textos demasiado largos. Si Claude falla (timeout, 429, 5xx,
  rechazo, respuesta cortada o JSON inválido) o el validador encuentra algo, se usa la plantilla y la versión
  guarda el origen y el motivo.
- (minor) **PDF con fpdf2** (Python puro): CV inspirado en el diseño del CV v2 y carta de una página.
- (minor) **Versiones guardadas por postulación** (tabla `documentos_postulacion`, migración `0007`) con el
  contenido, los hechos citados y los bytes de los dos PDF. Borrar la postulación borra sus documentos.
- (minor) API: `POST/GET /postulaciones/{id}/documentos`, `GET /documentos/{id}`, `GET /documentos/{id}/cv.pdf` y
  `/carta.pdf`, `GET /documentos/redactor`. Errores `perfil_cv_no_configurado` (409), `perfil_cv_invalido` (422) y
  `documento_no_encontrado` (404).
- (minor) UI: tarjeta **CV y carta** en el detalle de la postulación (quién redacta, idioma, generar, versiones,
  ver el texto y bajar los PDF).
- Variables `PERFIL_CV_PATH`, `ANTHROPIC_API_KEY`, `CLAUDE_MODELO`, `CLAUDE_TIMEOUT_SEGUNDOS` y
  `CLAUDE_REINTENTOS`. Dependencias `anthropic` y `fpdf2` (y `pypdf` para los tests).

## [0.8.0] — 2026-12-01

Módulo Servicios: **contratos de mantención, MRR, horas y panel semanal**. Lo que se vende ya se puede medir
contra las metas del plan de negocio ([ADR 0005](docs/adr/0005-contratos-de-mantencion-y-mrr.md)).

### Añadido
- (minor) **Contratos de mantención** (`domain/servicios/contratos.py`): nacen de una oportunidad **ganada** y
  copian el plan al firmar (precio y horas pactados: cambiar el catálogo no los mueve). Estados activo, pausado
  y terminado (terminar exige motivo), cambio de plan con fecha efectiva, e historial que no admite fechas hacia
  atrás.
- (minor) **MRR reproducible**: `mrr_en()` y `serie_mrr()` reconstruyen cada contrato a partir del historial, así
  el MRR de un mes pasado no cambia al editar el contrato de hoy. Un contrato pausado sale del MRR.
- (minor) **Horas por mes**: registro de horas trabajadas; aviso de «horas excedidas» sobre el plan y tarifa
  efectiva del mes (precio / horas) con aviso bajo la tarifa mínima del catálogo.
- (minor) **Capacidad**: aviso (no bloqueo) al pasar de 4 mantenciones o de 2 planes Pro.
- (minor) **Métricas semanales** (`domain/servicios/metricas.py`): contactos contra la meta de 25, reuniones,
  propuestas, ganadas, perdidas, desarrollo facturado, altas y bajas de contratos, más el MRR y los clientes
  contra las metas de USD 1.500 y 3 clientes.
- (minor) API: `POST/GET /contratos`, `GET /contratos/{id}`, `POST /contratos/{id}/estado`, `/plan` y `/horas`,
  `GET /oportunidades/{id}/contratos`, `GET /metricas/servicios?semana=` y `GET /metricas/mrr?meses=` (1–36).
  Errores `contrato_invalido` (422), `contrato_no_encontrado` (404), `contrato_duplicado` (409) y
  `oportunidad_no_ganada` (409).
- (minor) UI **Contratos** (`/contratos`, `/contrato/{id}`) y **Panel** (`/panel`): MRR contra la meta, avisos,
  estados, cambio de plan, horas e historial; gráfico del MRR de 12 meses en SVG con la meta punteada. En la
  oportunidad ganada, «Abrir contrato de mantención» o «Ver contrato».
- Migración `0006` (expand): tabla `contratos`.

### Cambiado
- (patch) **Borrar un prospecto borra también sus contratos** (borrado real del ADR 0003), antes que el prospecto.
- (patch) La semana de lunes a lunes en hora de Chile pasa a `domain/semanas.py`, compartida por postulaciones y
  Servicios (mismo comportamiento).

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
