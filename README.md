# ApplyOps — búsqueda de trabajo continua, dirigida y con el clic final humano

[![CI](https://github.com/NicolasAndresCL/ApplyOps/actions/workflows/ci.yml/badge.svg)](https://github.com/NicolasAndresCL/ApplyOps/actions/workflows/ci.yml)
![Versión](https://img.shields.io/badge/versi%C3%B3n-0.15.0-blue)
![Python](https://img.shields.io/badge/python-3.14-3776AB)

| | |
|---|---|
| **Versión** | 0.15.0 |
| **Fecha** | 5 de diciembre de 2026 |
| **Autor** | [Nicolás Andrés Cano Leal](#autor) |

ApplyOps automatiza **lo que conviene automatizar** de una búsqueda de trabajo: **recolectar ofertas**
de fuentes con API pública (Get on Board, Remotive, Himalayas y los job boards de tus empresas objetivo en
Greenhouse, Lever y Ashby; la misma vacante en varias fuentes se muestra una vez), **puntuarlas contra el perfil** (stack, sueldo, modalidad, seniority,
idioma) con un desglose que explica cada punto, **generar CV y carta adaptados** a cada una (en PDF, solo con
hechos de tu perfil: Claude reordena y redacta si hay API key, y un validador rechaza lo inventado) y **llevar
el seguimiento** (postulada, entrevista, respuesta, con recordatorio a los 7 días y resumen semanal contra
la meta de 5–10 postulaciones). Lo que **no** hace es postular: el clic final
siempre lo da una persona ([ADR 0001](docs/adr/0001-fuentes-legitimas-y-clic-humano.md)).

Desde la 0.5.0 también sirve para **vender servicios** (apps llave en mano con mantención): un
**embudo comercial** registra prospectos y oportunidades y las lleva de «identificado» a «ganado» o
«perdido», y un **cotizador** arma la cotización con tu catálogo de paquetes y planes de mantención
(hitos de pago, horas y tarifa efectiva) y redacta la propuesta en Markdown. Los **contratos de mantención**
llevan el MRR, las horas reales de cada cliente y un panel semanal contra las metas del plan de negocio.
Tampoco ahí contacta a nadie:
anota lo que hiciste y la propuesta la envías tú
([ADR 0003](docs/adr/0003-embudo-comercial-sin-contacto-automatizado.md)).

- **Backend:** FastAPI, arquitectura hexagonal (dominio puro, puertos y adaptadores).
- **Persistencia:** PostgreSQL 16 con SQLAlchemy 2 y migraciones Alembic.
- **Fuentes:** Get on Board (API pública). Remotive, RemoteOK, Himalayas, We Work Remotely, Torre.ai y
  los ATS públicos de Greenhouse, Lever y Ashby en el hito 5.
- **Interfaz:** NiceGUI 4 consumiendo la API por HTTP, con los temas de Jaime (Luffy, Zoro y Eren) y el Cian del portafolio.
- **Todo dockerizado:** imagen multi-stage no-root y Docker Compose (UI + API + PostgreSQL).

**Fuente de verdad:** la tabla `ofertas` en PostgreSQL. Los criterios de búsqueda viven en
`perfil/busqueda.yaml`; los hechos del CV, en `perfil/perfil.yaml`.

| Hito | Entrega | Estado |
|---|---|---|
| 0 | Esqueleto, CI, Docker | ✅ 0.1.0 |
| 1 | Recolección Get on Board + scoring + API | ✅ 0.2.0 |
| 2 | UI NiceGUI: bandeja priorizada, detalle con desglose, carga manual (LinkedIn, Indeed…) y temas | ✅ 0.3.0 |
| 3 | CV y carta adaptados (plantilla + Claude, sin inventar hechos) → PDF | ✅ 0.9.0 |
| 4 | Seguimiento: estados, historial, recordatorios, resumen semanal | ✅ 0.7.0 |
| 5 | Más fuentes (Remotive, Himalayas) y ATS de empresas objetivo, deduplicación, circuit breaker | ✅ 0.11.0 |
| 6 | Despliegue en el VPS. Lado de la app (token, límites de frecuencia, `/metrics`, access log JSON, drenaje al apagar, `GET /avisos/diario` para n8n) ✅ 0.12.0; manifiestos de Kubernetes (k3s), protección de `main` en Terraform y pipeline Jenkins ✅ 0.13.0; imagen publicada por tag en GHCR ✅ 0.14.0; falta el VPS (RAM), respaldos programados y el flujo de n8n | ⏳ |
| S | Servicios: embudo de prospectos (✅ 0.5.0), cotizador (✅ 0.6.0), contratos, MRR y panel (✅ 0.8.0), fuentes de oportunidades con puntaje (✅ 0.10.0), sin contacto automatizado ([ADR 0003](docs/adr/0003-embudo-comercial-sin-contacto-automatizado.md)) | ⏳ |

## Arquitectura

```
ApplyOps/
├── src/applyops/
│   ├── domain/                  # núcleo puro: no importa FastAPI, httpx ni SQLAlchemy
│   │   ├── oferta.py            # Oferta normalizada + invariantes; clave natural fuente:id
│   │   ├── perfil.py            # criterios de búsqueda y pesos (deben sumar 100)
│   │   ├── scoring.py           # puntuar(): función pura, desglose explicable
│   │   ├── postulaciones.py     # estados, historial, toca_seguimiento() y resumir_semana() puros
│   │   ├── cv.py                # PerfilCv (hechos con id), seleccionar() por la oferta, DocumentoGenerado
│   │   ├── cv_redaccion.py      # validar_redaccion() (cifras, tecnologías, ids) y la plantilla es/en
│   │   ├── puertos.py           # Protocol: FuenteOfertas, RepoOfertas, RepoPostulaciones, RedactorCv…
│   │   ├── errores.py           # errores tipados; cada uno con su `codigo`
│   │   ├── semanas.py           # semana_que_contiene(): lunes a lunes en hora de Chile
│   │   ├── dedupe.py            # grupo_de() y agrupar(): una oferta por vacante, «también en» el resto
│   │   ├── empresas.py          # empresas objetivo y su ATS (greenhouse, lever, ashby)
│   │   ├── avisos.py            # armar_resumen_diario(): qué entra al aviso de n8n y su texto plano
│   │   └── servicios/           # embudo.py · cotizacion.py (cotizar()) · contratos.py (mrr_en(), horas) · metricas.py · oportunidades_externas.py (puntuar_oportunidad()) · puertos.py
│   ├── application/
│   │   ├── recolectar.py        # recorre fuentes, deduplica, puntúa y guarda; degrada por fuente
│   │   ├── registrar_manual.py  # oferta copiada a mano; clave = hash de la URL sin rastreo
│   │   ├── consultar.py         # bandeja priorizada y detalle
│   │   ├── postulaciones.py     # SeguirPostulaciones: foto de la oferta, estados, semana en hora de Chile
│   │   ├── documentos.py        # GenerarDocumentos: selecciona, redacta (Claude o plantilla), valida, PDF
│   │   ├── avisos.py            # ResumirDia: junta ofertas, oportunidades y seguimientos para el resumen diario
│   │   └── servicios/           # embudo.py (GestionarEmbudo) · cotizador.py · contratos.py (GestionarContratos, métricas) · oportunidades_externas.py (recolectar, consultar, llevar al embudo)
│   ├── adapters/
│   │   ├── inbound/api/         # routers FastAPI, esquemas (contrato), errores, correlation id
│   │   │   ├── proteccion.py    # token Bearer (tiempo constante) y límites de frecuencia → 401 / 429
│   │   │   └── observabilidad.py # /metrics (Prometheus, registro propio) y access log JSON por plantilla de ruta
│   │   ├── inbound/ui/          # NiceGUI: otro proceso, habla con la API por HTTP
│   │   │   ├── cliente.py       # httpx asíncrono con timeout y errores tipados
│   │   │   ├── vistas.py        # bandeja, detalle, carga manual y ajustes (ui.sub_pages)
│   │   │   ├── vistas_embudo.py # kanban por etapa y detalle de oportunidad con historial
│   │   │   ├── vista_cotizador.py # cotización en vivo, guardado y propuesta copiable
│   │   │   ├── vistas_postulaciones.py # resumen semanal, «toca seguimiento», estados e historial
│   │   │   ├── vistas_documentos.py # tarjeta «CV y carta»: generar, versiones y descarga de los PDF
│   │   │   ├── vistas_licitaciones.py # licitaciones y encargos freelance con desglose y «Llevar al embudo»
│   │   │   ├── vistas_contratos.py # MRR contra la meta, estados, cambio de plan, horas e historial
│   │   │   ├── vista_panel.py   # métricas de la semana, MRR y gráfico SVG de 12 meses, avisos
│   │   │   ├── comunes.py       # piezas compartidas: pildora, tarjeta_error, Marcar
│   │   │   ├── temas/           # paletas y pieles: Jaime (Mugiwara, Gear 5, Zoro, Eren) + Cian (portafolio)
│   │   │   └── main.py          # composition root de la UI
│   │   └── outbound/
│   │       ├── getonboard.py        # adaptador Get on Board (contrato verificado con fixtures reales)
│   │       ├── remotive.py          # una descarga cada ≥ 6 h (máx. 4 al día), filtro por consulta en el cliente
│   │       ├── himalayas.py         # búsqueda por palabra clave con tope de páginas; vence por expiryDate
│   │       ├── ats.py               # Greenhouse, Lever y Ashby para las empresas objetivo
│   │       ├── empresas_objetivo_yaml.py # carga perfil/empresas_objetivo.yaml
│   │       ├── sueldos.py · ubicacion.py · texto.py · cache_ttl.py · mapeo.py # normalización común de fuentes
│   │       ├── getonboard_freelance.py # encargos freelance de Get on Board (modalidad 3)
│   │       ├── mercadopublico.py    # licitaciones con ticket (SecretStr, redactado); detalle por código de a uno
│   │       ├── criterios_oportunidades_yaml.py # carga y valida perfil/oportunidades.yaml
│   │       ├── repo_oportunidades_externas_sqlalchemy.py # oportunidades puntuadas; vencen si la fuente respondió completa
│   │       ├── http_resiliente.py   # timeout, reintento con backoff + jitter, errores tipados
│   │       ├── repo_sqlalchemy.py   # repositorio idempotente
│   │       ├── repo_embudo_sqlalchemy.py # prospectos y oportunidades; borrado real en cascada
│   │       ├── repo_postulaciones_sqlalchemy.py # una por oferta (UNIQUE → 409); historial en JSON
│   │       ├── repo_contratos_sqlalchemy.py # historial y horas en JSON; borrado por prospecto
│   │       ├── repo_documentos_sqlalchemy.py # versiones de CV y carta con sus PDF, por postulación
│   │       ├── redactor_claude.py   # SDK anthropic, salida estructurada; todo fallo → plantilla
│   │       ├── pdf_fpdf.py          # CV y carta en PDF con fpdf2 (Python puro)
│   │       ├── perfil_cv_yaml.py    # carga y valida perfil/perfil.yaml (hechos del CV, es/en)
│   │       ├── catalogo_yaml.py     # carga y valida perfil/catalogo_servicios.yaml
│   │       └── perfil_yaml.py       # carga y valida perfil/busqueda.yaml con Pydantic
│   ├── infra/                   # settings, logs JSON, motor de BD, recolección programada (drena al apagar), límite_frecuencia (ventana deslizante)
│   └── main.py                  # composition root: único lugar que conoce las clases concretas
├── migrations/                  # Alembic; la URL sale de DATABASE_URL, nunca del .ini
├── perfil/                      # busqueda, perfil (CV), catalogo_servicios, oportunidades y empresas_objetivo: .example versionados; los reales no
├── assets/temas/                # imágenes de los personajes: NO versionadas (derechos de autor)
├── scripts/                     # ci_local.ps1 (clon del CI) · importar_temas_jaime.ps1 · k8s_probar.sh (k3s efímero) · probar_respaldo.sh
├── deploy/k8s/                  # Kustomize: base + overlays local (k3s en Docker) y vps; ver su README
├── deploy/respaldos/            # respaldar.sh (pg_dump verificado, checksum, rotación) y restaurar.sh
├── deploy/prometheus/           # alertas.yml (9 alertas con runbook) y alertas_test.yml (promtool)
├── infra/terraform/github/      # ruleset de `main` como código (PR + checks + squash); ver su README
├── infra/jenkins/               # controller Jenkins reproducible (JCasC, plugins fijados) para el Jenkinsfile
├── Jenkinsfile                  # mismo pipeline que el CI de Actions, con agentes Docker efímeros
├── tests/{unit,integration,ui}  # ui: NiceGUI simulado contra la API real sobre fakes
├── docs/adr/                    # 0001 fuentes legítimas y clic humano · 0002 scoring explicable · 0003 embudo sin contacto automatizado · 0004 seguimiento de postulaciones · 0005 contratos y MRR · 0006 CV y carta con hechos verificables · 0007 fuentes de oportunidades y scoring · 0008 más fuentes y dedupe · 0009 exponer la API · 0010 infraestructura como código · 0011 idioma inferido
├── docs/runbooks/               # fuente-sin-datos · api-rechaza-peticiones (401/429) · api-caida · api-errores-5xx · respaldos
├── Dockerfile                   # multi-stage, no-root, HEALTHCHECK a /health
└── docker-compose.yml           # api + PostgreSQL 16 con healthcheck; migra al arrancar
```

**Flujo:** `fuente (API pública) → adaptador → RecolectarOfertas → puntuar() → RepoOfertas → PostgreSQL`
y `navegador → UI (NiceGUI) → HTTP → router → caso de uso → RepoOfertas`. El dominio no conoce a nadie;
la UI no importa casos de uso, y los adaptadores no se hablan entre sí.

## Levantar con Docker

```bash
cp .env.example .env    # y cambiar POSTGRES_PASSWORD (y UI_STORAGE_SECRET para recordar el tema)
cp perfil/busqueda.example.yaml perfil/busqueda.yaml    # y ajustar tus criterios
cp perfil/catalogo_servicios.example.yaml perfil/catalogo_servicios.yaml   # opcional: tus precios
./scripts/importar_temas_jaime.ps1                      # opcional: imágenes de los temas desde Jaime
docker compose up -d --build --wait
```

Abre <http://127.0.0.1:8080> y pulsa **Recolectar ahora**. El contenedor de la API aplica
`alembic upgrade head` antes de arrancar.

| Servicio | URL |
|---|---|
| UI | <http://127.0.0.1:8080> |
| API | <http://127.0.0.1:8000> |
| OpenAPI | <http://127.0.0.1:8000/docs> |
| PostgreSQL | `127.0.0.1:5433` (solo local; 5433 para no chocar con un PostgreSQL local) |

`docker compose down` baja el stack y **conserva** la base de datos; `docker compose down -v`
**la borra**.

**Respaldos**: `docker compose --profile respaldo run --rm respaldo` deja un `pg_dump` verificado, con su `.sha256`,
en `respaldos/` (gitignored, permisos 600: trae datos personales) y conserva los 14 más nuevos. Restaurar deja la base
idéntica al respaldo y guarda la anterior como `applyops_antes_<fecha>` hasta que la borres. Cómo programarlo, restaurar y
hacer el simulacro mensual: [docs/runbooks/respaldos.md](docs/runbooks/respaldos.md).

## Desplegar en Kubernetes, Terraform y Jenkins

Compose sigue siendo la forma de trabajar en local. Para el VPS y para CI hay tres piezas más
([ADR 0010](docs/adr/0010-infraestructura-como-codigo.md)), cada una con su guía paso a paso:

| Pieza | Qué hace | Cómo se verifica | Guía |
|---|---|---|---|
| **Kubernetes** (`deploy/k8s/`) | Kustomize con base y overlays `local` (k3s en Docker) y `vps` (k3s del VPS, Traefik, TLS, `basicAuth` delante de la UI, `API_EXIGIR_TOKEN=true`). Una réplica con `Recreate` (las migraciones corren al arrancar), probes `/health` y `/ready`, PSA `restricted`, no-root, raíz de solo lectura y NetworkPolicy que solo abre Traefik→UI→API→PostgreSQL. | `bash scripts/k8s_probar.sh` levanta un k3s efímero, despliega, prueba `/health`, `/ready`, el token, la UI y las NetworkPolicy, y lo borra todo. En CI: `kustomize` + `kubeconform -strict`. | [deploy/k8s/README.md](deploy/k8s/README.md) |
| **Terraform** (`infra/terraform/github/`) | El ruleset de `main`: solo por PR, los 4 checks del CI emitidos por GitHub Actions, solo squash, sin force-push ni borrado; el admin puede saltárselo solo vía PR. | CI: `fmt -check`, `validate` y `tflint`. El `plan` y el `apply` los corre el dueño con su token. | [infra/terraform/github/README.md](infra/terraform/github/README.md) |
| **Jenkins** (`Jenkinsfile`, `infra/jenkins/`) | El mismo pipeline que Actions (lint → tests con PostgreSQL → imagen arranca → infraestructura), con agentes Docker efímeros, en un controller local reproducible (JCasC, plugins fijados). | Linter declarativo y builds reales en el controller local (`127.0.0.1:8090`). | [infra/jenkins/README.md](infra/jenkins/README.md) |

GitHub Actions sigue siendo el CI que decide el merge; Jenkins es la paridad self-hosted.

**Alertas** (`deploy/prometheus/alertas.yml`): API caída o sin raspar, tasa de 5xx, fuente con dato viejo, que nunca
corrió, con error sostenido o con el circuito abierto, y respaldo viejo o inexistente. Cada una enlaza su runbook
(`docs/runbooks/`) y tiene tests de `promtool` con un caso que dispara y otro que no.

**Imagen publicada**: cada tag `vX.Y.Z` dispara dos workflows, `release.yml` (la release con las notas del CHANGELOG) e
`imagen.yml`, que construye la imagen, comprueba que trae la versión del tag, que no lleva el perfil real ni `.env`
y que no corre como root, y recién entonces la sube a `ghcr.io/nicolasandrescl/applyops:X.Y.Z` con procedencia y
SBOM. Sin `latest`: el overlay `vps` despliega siempre una versión exacta.

## Correr en local sin Docker

Requiere **Python 3.14** y un PostgreSQL (o SQLite para probar: `sqlite+pysqlite:///applyops.db`).

```powershell
py -3.14 -m venv env
env\Scripts\activate
pip install -e ".[dev]"
$env:DATABASE_URL = "postgresql+psycopg://applyops:<clave>@localhost:5433/applyops"
alembic upgrade head
uvicorn applyops.main:crear_app --factory --reload       # API en :8000
python -m applyops.adapters.inbound.ui.main               # UI en :8080 (otra terminal)
```

## Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/health` | Vivo: responde sin tocar dependencias. |
| GET | `/ready` | Listo: 200 si la base responde, 503 si no. |
| GET | `/metrics` | Métricas en formato Prometheus: peticiones y latencia por ruta, estado de cada fuente, versión. |
| GET | `/avisos/diario` | Resumen para n8n: ofertas y oportunidades nuevas (`horas`, 1–168; `min_puntaje`, 0–100; `tope`, 1–20; fuera de rango: 422 `entrada_invalida`) y seguimientos pendientes, con `hay_novedades` y `texto` listo para Telegram (una línea por campo; licitaciones ya cerradas fuera). |
| GET | `/ofertas` | Bandeja priorizada. Query: `min_puntaje` (0–100), `incluir_descartadas`, `incluir_vencidas`, `idioma` (`es`, `en`, `pt` o `no_indica`), `limite` (1–500). |
| GET | `/ofertas/{clave}` | Detalle con descripción y desglose del puntaje. |
| POST | `/ofertas` | Carga a mano una oferta (LinkedIn, Indeed…); 201 con la oferta puntuada. La misma URL actualiza. |
| POST | `/recolecciones` | Recolecta de todas las fuentes y devuelve el resumen por fuente. |
| GET | `/fuentes` | Cada fuente de ofertas: habilitada, última recolección y estado del circuit breaker. |
| GET | `/postulaciones` | Postulaciones, actividad más reciente primero. Query: `estado`, `seguimiento=true` (solo las que tocan seguimiento). |
| POST | `/postulaciones` | Empieza a seguir una oferta (`oferta_clave`, `nota` opcional): nace «guardada» con la foto de la oferta; 201. |
| GET | `/postulaciones/resumen-semanal` | Resumen de la semana (lunes a lunes, hora de Chile) que contiene `semana` (fecha; por defecto hoy). |
| GET / DELETE | `/postulaciones/{id}` | Detalle con historial, `siguientes`, `proximo_seguimiento` y `toca_seguimiento`; o borrado real (204). |
| POST | `/postulaciones/{id}/estado` | Registra el paso a otro estado (`destino`, `nota`, `motivo` opcional al cerrar). |
| POST | `/postulaciones/{id}/notas` | Suma una nota (p. ej. una ronda de entrevista); reinicia el plazo de seguimiento. |
| GET | `/ofertas/{clave}/postulacion` | La postulación de esa oferta, o 404 si aún no se sigue. |
| POST | `/postulaciones/{id}/documentos` | Genera y guarda CV y carta adaptados (`idioma`: `es`, `en` o automático por la oferta; `usar_claude`). 201 con el contenido, el `origen` (`claude` o `plantilla`) y el `motivo_respaldo`. |
| GET | `/postulaciones/{id}/documentos` | Versiones generadas para esa postulación, la más nueva primero. |
| GET | `/documentos/{id}` | Una versión: contenido, hechos citados, origen y modelo. |
| GET | `/documentos/{id}/cv.pdf` · `/documentos/{id}/carta.pdf` | El PDF guardado, como descarga (`CV_<Empresa>_<fecha>.pdf`). |
| GET | `/documentos/redactor` | Si el perfil del CV está configurado y quién redacta (`claude` con su modelo, o `plantilla`). |
| POST | `/recolecciones/oportunidades` | Recolecta licitaciones y encargos freelance (candado propio: no bloquea la de ofertas); 409 si ya hay una en curso. |
| GET | `/oportunidades-externas` | Oportunidades de mayor a menor puntaje; query `fuente`, `min_puntaje`, `incluir_descartadas`, `incluir_vencidas`, `limite`. |
| GET | `/oportunidades-externas/fuentes` | Cada fuente: si está configurada y su última recolección. |
| GET | `/oportunidades-externas/{clave}` | Detalle con el desglose del puntaje. |
| POST | `/oportunidades-externas/{clave}/embudo` | Crea prospecto y oportunidad en «identificado»; 201, o 409 si ya se llevó. No contacta a nadie. |
| GET / POST | `/prospectos` | Lista (más recientes primero) o registra un prospecto: empresa, canal y contacto comercial. |
| DELETE | `/prospectos/{id}` | Borrado real del prospecto y sus oportunidades (solicitud de supresión); 204. |
| GET | `/oportunidades` | Embudo con su prospecto; query `etapa` para una sola columna. |
| POST | `/oportunidades` | Abre una oportunidad en «identificado» para un prospecto existente; 201. |
| GET | `/oportunidades/{id}` | Detalle con historial y `siguientes` (etapas a las que puede pasar). |
| PATCH | `/oportunidades/{id}/etapa` | Registra el paso a otra etapa (`etapa`, `nota`; `motivo` obligatorio para «perdido»). |
| GET / POST | `/contratos` | Lista (query `estado`) o abre un contrato desde una oportunidad **ganada** (`oportunidad_id`, `plan` opcional: por defecto el cotizado, `inicio`); 201. |
| GET | `/contratos/{id}` | Detalle con historial, horas, `siguientes` y resumen de horas del mes. |
| POST | `/contratos/{id}/estado` | Pausa, reanuda (`activo`) o termina (`motivo` obligatorio), con `fecha` efectiva opcional. |
| POST | `/contratos/{id}/plan` | Cambio de plan con fecha efectiva; el nuevo precio rige desde ese día. |
| POST | `/contratos/{id}/horas` | Registra horas trabajadas (`fecha`, `horas` > 0 y ≤ 24, `nota`). |
| GET | `/oportunidades/{id}/contratos` | Contratos de una oportunidad. |
| GET | `/metricas/servicios` | Métricas de la semana (`semana=AAAA-MM-DD`) contra las metas, más MRR y avisos a hoy. |
| GET | `/metricas/mrr` | Serie mensual del MRR (`meses`, 1–36; por defecto 12). |
| GET | `/catalogo` | Paquetes, extras, planes de mantención, hitos de pago y tarifas. |
| POST | `/cotizaciones/simular` | Cotiza sin guardar: `paquete`, `extras`, `plan`, `descuento_pct` (0–30). |
| PUT | `/oportunidades/{id}/cotizacion` | Guarda la selección en la oportunidad; su monto estimado pasa a ser el total. |
| GET | `/oportunidades/{id}/cotizacion` | La cotización guardada, recalculada con el catálogo vigente. |
| GET | `/oportunidades/{id}/propuesta` | Borrador de propuesta en Markdown (`text/markdown`), para revisar y enviar a mano. |

Todo error tiene la misma forma; el cliente distingue por `codigo`:

```json
{"error": {"codigo": "oferta_no_encontrada", "mensaje": "No existe la oferta 'getonboard:xyz'"}}
```

| Código | HTTP | Cuándo |
|---|---|---|
| `oferta_no_encontrada` | 404 | La clave no existe. |
| `recoleccion_en_curso` | 409 | Ya hay una recolección corriendo (manual o programada). |
| `entrada_invalida` | 422 | El cuerpo no cumple el esquema (URL mal formada, campo faltante…). |
| `oferta_invalida` | 422 | Los datos violan una regla de la oferta (sueldo mínimo mayor que el máximo). |
| `postulacion_no_encontrada` | 404 | El id no existe, o la oferta aún no tiene postulación. |
| `postulacion_invalida` | 422 | Nota vacía, o falta título o URL. |
| `postulacion_duplicada` | 409 | Esa oferta ya tiene postulación. |
| `prospecto_no_encontrado` / `oportunidad_no_encontrada` | 404 | El id del embudo no existe. |
| `prospecto_invalido` | 422 | Empresa o título vacíos, o monto negativo. |
| `transicion_invalida` | 409 | La etapa o el estado destino no está permitido desde el actual, o falta el motivo de pérdida. |
| `contrato_no_encontrado` | 404 | El id del contrato no existe. |
| `contrato_invalido` | 422 | Fecha efectiva hacia atrás, mismo plan, terminar sin motivo u horas fuera de rango. |
| `contrato_duplicado` | 409 | La oportunidad ya tiene un contrato sin terminar. |
| `oportunidad_no_ganada` | 409 | Solo una oportunidad en «ganado» abre contrato. |
| `perfil_cv_no_configurado` | 409 | No existe `perfil/perfil.yaml`: copiar el `.example` y completarlo. |
| `perfil_cv_invalido` | 422 | El perfil del CV está mal escrito (YAML roto, campo faltante, ids repetidos). |
| `documento_no_encontrado` | 404 | El id del documento generado no existe. |
| `oportunidad_externa_no_encontrada` | 404 | La clave de la oportunidad externa no existe. |
| `oportunidad_externa_ya_en_embudo` | 409 | Ya se llevó al embudo; el mensaje trae el id de la oportunidad. |
| `recoleccion_oportunidades_en_curso` | 409 | Ya hay una recolección de oportunidades corriendo. |
| `criterios_oportunidades_invalidos` | 422 | `perfil/oportunidades.yaml` mal escrito o pesos que no suman 100. |
| `oportunidad_externa_invalida` | 422 | Una fuente entregó una oportunidad sin los datos mínimos. |
| `cotizacion_invalida` | 422 | Paquete, extra o plan que no está en el catálogo. |
| `cotizacion_no_guardada` | 404 | La oportunidad aún no tiene cotización. |
| `no_autenticado` | 401 | Con `API_TOKEN` definido: falta `Authorization: Bearer …` o el token no coincide. |
| `limite_frecuencia` | 429 | Se agotó el cupo por hora de una ruta cara; `Retry-After` dice cuántos segundos esperar. |
| `ruta_no_encontrada` / `metodo_no_permitido` | 404 / 405 | La ruta o el método no existen. |
| `error_interno` | 500 | Bug: el detalle va al log, nunca a la respuesta. |

Cada respuesta trae `X-Correlation-ID` (se respeta el que envíe el cliente) y los logs JSON lo incluyen.

**Autenticación.** Con `API_TOKEN` definido, todo salvo `/health` y `/ready` exige
`Authorization: Bearer <token>` (también `/metrics`). La documentación (`/docs`, `/openapi.json`) queda
pública —el código ya lo es— y declara el esquema Bearer: en Swagger, «Authorize» con el token. La UI manda el mismo token desde el
servidor; n8n y Prometheus lo llevan en su configuración. Sin `API_TOKEN` no se pide nada: solo vale
mientras la API escuche en `127.0.0.1` ([ADR 0009](docs/adr/0009-exponer-la-api.md)).

**Límites de frecuencia** (por hora, en memoria): `POST /recolecciones` y `POST /recolecciones/oportunidades`
(`LIMITE_RECOLECCIONES_POR_HORA`, 6, cada una con su cupo) y `POST /postulaciones/{id}/documentos`
(`LIMITE_DOCUMENTOS_POR_HORA`, 20). Al agotarse: 429 `limite_frecuencia` con `Retry-After`.

## La interfaz

- **Bandeja:** ofertas de mayor a menor puntaje, con color por tramo (≥ 75 alto, ≥ 50 medio), filtro de
  puntaje mínimo, **idioma que pide la oferta** (casi ninguna fuente lo publica: ApplyOps lo infiere del texto y
  lo muestra «Inglés (inferido)»; ver [ADR 0011](docs/adr/0011-idioma-inferido.md)), «Ver descartadas» (con su
  motivo) y **Recolectar ahora**. Una vacante publicada en varias fuentes
  sale una vez, con la pastilla «También en: …».
- **Detalle:** datos de la oferta, **por qué tiene ese puntaje** (una barra por componente con su
  explicación) y **Abrir la oferta para postular**, que lleva al portal: el clic final es tuyo. Con
  **Seguir postulación** empiezas a llevar su seguimiento (o **Ver postulación** si ya la sigues). Muestra la
  fuente («Vía Remotive» / «Vía Himalayas» con su enlace, como piden sus condiciones) y dónde más está publicada.
- **Postulaciones:** arriba, el resumen de la semana (postuladas contra la meta 5–10, entrevistas, ofertas,
  tasa de respuesta y cuántas tocan seguimiento); abajo, la lista con filtro por estado y «Solo toca
  seguimiento». En el detalle se registra cada avance con una nota (cerrar como rechazada o retirada admite
  motivo), se anotan las rondas de entrevista, se ve el historial y se puede borrar. Tras **7 días** sin
  actividad en postulada, entrevista u oferta aparece la insignia **Toca seguimiento**: el aviso es solo en la
  app y escribirle a la empresa lo haces tú.
- **CV y carta** (en el detalle de la postulación): dice quién redacta (Claude con su modelo, o la plantilla si
  no hay `ANTHROPIC_API_KEY`), elige idioma (automático, español o inglés) y genera. Cada versión queda guardada
  con su fecha, idioma y origen; si se usó la plantilla, dice por qué. «Ver resumen y carta» muestra el texto, y
  **Bajar CV** / **Bajar carta** descargan el PDF exacto de esa versión. Enviarlo y postular lo haces tú.
- **Cargar oferta:** formulario para ofertas de portales sin API; la API la puntúa igual que a las
  recolectadas.
- **Embudo:** kanban con una columna por etapa (identificado → contactado → reunión → propuesta →
  ganado o perdido) y un formulario para abrir prospecto y oportunidad de una vez. En el detalle se
  registra cada avance con una nota (perder pide el motivo), se ve el historial y se puede borrar el
  prospecto. Los botones solo ofrecen las etapas que la API permite.
- **Cotizador:** paquete, extras, plan de mantención y descuento; el total, los pagos 40/40/20, las horas,
  la **tarifa efectiva** (en amarillo bajo tu mínimo) y el primer año se recalculan en vivo. Desde una
  oportunidad, «Guardar y ver propuesta» fija su monto y muestra la propuesta en Markdown para copiarla.
  Los precios salen de `perfil/catalogo_servicios.yaml` (si no existe, el `.example`).
- **Licitaciones:** licitaciones de Mercado Público y encargos freelance de Get on Board, de mayor a menor
  puntaje, con el estado de cada fuente, filtros por fuente y puntaje mínimo, «Ver descartadas» y el desglose del
  puntaje. **Llevar al embudo** crea el prospecto y la oportunidad; ofertar lo haces tú. Sin ticket de Mercado
  Público, la vista explica cómo pedirlo y recolecta solo Get on Board.
- **Contratos:** el MRR contra la meta de USD 1.500 y los clientes contra la meta de 3, avisos de capacidad
  (más de 4 mantenciones o de 2 Pro) y la lista con la insignia «Horas excedidas». En el detalle se pausa,
  reanuda o termina (con motivo), se cambia de plan con fecha efectiva, se registran horas y se ve la tarifa
  efectiva del mes (en amarillo bajo tu mínimo). Desde una oportunidad ganada, «Abrir contrato de mantención».
- **Panel:** la semana del embudo (contactos contra la meta de 25, reuniones, propuestas, ganadas, desarrollo
  facturado, altas y bajas), el MRR, un gráfico de 12 meses con la meta punteada y los avisos que piden atención.
- **Ajustes:** elegir tema (se recuerda por navegador), ver el estado de la API y de la base, y el de cada fuente
  (habilitada, última recolección y circuito).
- **Temas** copiados de Jaime: 🏴‍☠️ Mugiwara y 🌞 Gear 5 (Luffy), ⚔️ Esmeralda (Zoro) y ⚡ Shingeki (Eren,
  por defecto). Las figuras y emblemas tienen derechos de autor y **no se versionan**:
  `scripts/importar_temas_jaime.ps1` los copia desde tu Jaime local a `assets/temas/`. Sin ellos, cada tema
  se ve con su paleta.
- **💠 Cian**, la identidad del portafolio: fondo aurora (cian, índigo y magenta), degradado de marca en
  títulos y menú, y glow en las tarjetas. Es CSS puro: se ve completo sin importar imágenes.
- **Si la API cae**, cada vista muestra el error con **Reintentar** en vez de romperse.

## Cómo se puntúa

| Componente | Máximo | Regla |
|---|---|---|
| Stack | 50 | Suma de pesos (1–3) de las skills mencionadas, saturada en `saturacion_stack`. Palabra completa, sin tildes, con sinónimos. |
| Modalidad | 20 | Factor por modalidad (remoto, remoto local, híbrido, presencial). |
| Sueldo | 15 | Rango en USD contra tu mínimo; si cruza el mínimo, vale la parte que lo supera. |
| Seniority | 10 | Factor por nivel pedido. |
| Idioma | 5 | Completo si está en tus idiomas o no se especifica. |

Un dato **no publicado** (sueldo, seniority, modalidad) recibe la **mitad** del componente: el 58 % de las
ofertas de Get on Board no publica sueldo. Se **descarta** (total 0, con motivo y desglose) la oferta con
una palabra excluida en el título, o híbrida/presencial/remota-local fuera de `paises_presenciales`.

**Vencimiento:** cuando una fuente responde completa, sus ofertas guardadas que ya no aparecen se marcan
vencidas y salen de la bandeja (probablemente se cerraron); si reaparecen, vuelven. Con una respuesta
parcial —una consulta caída, corte por el tope de páginas u ofertas omitidas— no se vence nada, y las
ofertas cargadas a mano nunca vencen.

**Oportunidades de Servicios** (`perfil/oportunidades.yaml`, [ADR 0007](docs/adr/0007-fuentes-de-oportunidades-y-scoring.md)):
palabras clave 50 (con peso y sinónimos; una palabra en el **título** pesa `multiplicador_titulo` veces más,
×2 por defecto, porque el título dice de qué es el encargo y la descripción suele listar todo el stack), monto
dentro de tu rango por moneda 25, días hasta el cierre 15 y región 10. Cambiar los criterios y reiniciar la API
re-puntúa todo lo guardado; cada recolección re-puntúa además lo vigente que no trajo. Lo desconocido vale la mitad; una palabra excluida en el título o un tipo de licitación no permitido
la descarta con su motivo.

## Variables de entorno

| Variable | Servicio | Por defecto | Para qué |
|---|---|---|---|
| **`POSTGRES_PASSWORD`** | db, api | — | Clave de PostgreSQL en Docker Compose. |
| **`DATABASE_URL`** | api | — (Compose la arma) | URL SQLAlchemy (`postgresql+psycopg://…`). |
| `PERFIL_BUSQUEDA_PATH` | api | `perfil/busqueda.yaml` | Criterios de scoring; si no existe, usa el ejemplo y lo avisa. |
| `CATALOGO_SERVICIOS_PATH` | api | `perfil/catalogo_servicios.yaml` | Precios del cotizador; si no existe, usa el ejemplo y lo avisa. |
| `PERFIL_CV_PATH` | api | `perfil/perfil.yaml` | Hechos del CV (es/en). Si no existe, la app arranca igual y generar responde `perfil_cv_no_configurado`. |
| `ANTHROPIC_API_KEY` | api | vacía | Activa la redacción con Claude; vacía = plantilla. Costo estimado: unos centavos de dólar por generación. |
| `CLAUDE_MODELO` | api | `claude-opus-5-5` | Modelo que redacta. |
| `CLAUDE_TIMEOUT_SEGUNDOS` / `CLAUDE_REINTENTOS` | api | `60` / `2` | Timeout y reintentos del SDK (429, 5xx y red); al agotarse, plantilla. |
| `RECOLECCION_INTERVALO_HORAS` | api | `0` | Cada cuántas horas recolectar sola; `0` = solo manual. |
| `PERFIL_OPORTUNIDADES_PATH` | api | `perfil/oportunidades.yaml` | Criterios de las oportunidades; si no existe, usa el ejemplo y lo avisa. |
| `MERCADOPUBLICO_TICKET` | api | vacío | Ticket personal de api.mercadopublico.cl (se pide con Clave Única). Vacío = fuente no configurada. Secreto. |
| `MERCADOPUBLICO_MAX_DETALLES` / `MERCADOPUBLICO_PAUSA_MS` | api | `60` / `300` | Tope de detalles por ciclo y pausa entre ellos. |
| `RECOLECCION_OPORTUNIDADES_INTERVALO_HORAS` | api | `0` | Cada cuántas horas recolectar oportunidades; `0` = solo manual. |
| `HTTP_TIMEOUT_SEGUNDOS` | api | `15` | Timeout de cada llamada a una fuente. |
| `HTTP_REINTENTOS` | api | `3` | Intentos ante 429/5xx/red (1–6). |
| `GETONBOARD_URL_BASE` | api | `https://www.getonbrd.com/api/v0` | Base de la API de Get on Board. |
| `GETONBOARD_MAX_PAGINAS` | api | `4` | Páginas de 50 por consulta. |
| `REMOTIVE_HABILITADA` / `REMOTIVE_INTERVALO_HORAS` | api | `true` / `6` | Remotive y cada cuánto se descarga (mínimo 6: su API pide máx. 4 al día). |
| `HIMALAYAS_HABILITADA` / `HIMALAYAS_MAX_PAGINAS` | api | `true` / `2` | Himalayas y páginas de 20 por consulta. |
| `EMPRESAS_OBJETIVO_PATH` | api | `perfil/empresas_objetivo.yaml` | Empresas cuyo job board (Greenhouse, Lever, Ashby) se consulta; si no existe, usa el ejemplo. |
| `API_TOKEN` | api, ui | vacío | Token Bearer (≥ 32 caracteres) que exige la API; la UI lo manda. Vacío = sin autenticación (solo `127.0.0.1`). Secreto. |
| `API_EXIGIR_TOKEN` | api | `false` | En `true` la API no arranca sin `API_TOKEN` (para el VPS). |
| `LIMITE_RECOLECCIONES_POR_HORA` / `LIMITE_DOCUMENTOS_POR_HORA` | api | `6` / `20` | Cupos por hora de las rutas caras; `0` = sin límite. |
| `APAGADO_DRENAJE_SEGUNDOS` | api | `30` | Al apagar, cuánto se espera a la recolección programada en curso (0–300). |
| `LOG_LEVEL` | api, ui | `INFO` | Nivel de logs. |
| `API_URL` | ui | `http://127.0.0.1:8000` (Compose: `http://api:8000`) | Dónde está la API. |
| `UI_HOST` / `UI_PUERTO` | ui | `127.0.0.1` / `8080` | Dónde escucha la UI. |
| `UI_STORAGE_SECRET` | ui | se genera uno por proceso | Firma la sesión donde se guarda el tema; fijarlo (≥ 16 caracteres) para que sobreviva a reinicios. |
| `TEMAS_ASSETS_DIR` | ui | `assets/temas` | Imágenes de los temas; si no existe, solo colores. |
| `DB_PUERTO_HOST` / `API_PUERTO_HOST` / `UI_PUERTO_HOST` | compose | `5433` / `8000` / `8080` | Puertos publicados en `127.0.0.1`. |

## Verificación

`scripts\ci_local.ps1 [-ConDocker]` clona HEAD en una carpeta temporal y reproduce el CI en un venv
nuevo con Python 3.14 (el runner solo ve lo versionado):

1. `ruff check` y `ruff format --check`.
2. `mypy` estricto (con el plugin de Pydantic).
3. `pytest` con cobertura mínima del **80 %**: hoy **1237 tests, 98 %**, en ~2 a 4 min según la carga de la máquina. En CI los de
   integración corren contra **PostgreSQL 16** (`DATABASE_URL_TEST`); en local, contra SQLite si no está
   definida. El esquema de prueba se crea **con las migraciones**, y un test compara modelos y
   migraciones. Los de la UI usan el `User` simulado de NiceGUI hablando por `httpx.ASGITransport` con la
   **API real** montada sobre fakes: prueban el contrato UI → HTTP → API sin red.
4. Con `-ConDocker`: `docker compose up --wait` en un proyecto y puertos propios (UI incluida),
   `/health` en 200, la UI responde y `down -v`.

El CI de Actions suma el job **«Infraestructura como código»**, en paralelo con el lint: renderiza los dos
overlays de Kubernetes y los valida con `kubeconform -strict` contra la API 1.34, corre `promtool check` y los tests
de las alertas, pasa shellcheck y `scripts/probar_respaldo.sh` (respalda, rota, borra la base, restaura y compara
una huella por tabla y el esquema), y pasa `terraform fmt -check`, `validate` y `tflint`. El despliegue real en k3s se prueba con `scripts/k8s_probar.sh` (no corre en CI: un clúster
por PR sería lento y no aporta más que el render validado).

Prueba punta a punta del 2026-11-25 contra la API real: **239 ofertas** recolectadas en ~7 s, segunda
corrida con **0 nuevas** (idempotente).

## Decisiones de diseño

- **El clic de postular es humano.** Automatizar la postulación viola los términos de LinkedIn e
  Indeed y rinde menos que 5–10 postulaciones dirigidas por semana. ApplyOps prioriza y prepara.
- **Solo fuentes con API o feed público.** Los portales sin API se cargarán a mano (hito 2) y se
  puntúan igual.
- **Scoring determinista y explicable, sin LLM** ([ADR 0002](docs/adr/0002-scoring-explicable.md)):
  reproducible, gratis de recalcular y con el porqué de cada punto. El LLM queda para redactar. Por eso
  se recalcula sin miedo: al arrancar la API y al final de cada recolección, lo guardado se re-puntúa con el
  `busqueda.yaml` vigente (solo se escribe lo que cambió), y la bandeja nunca mezcla dos perfiles.
- **Lo desconocido no es cero.** Penalizar a cero el sueldo no publicado hundiría a más de la mitad de
  las ofertas por falta de dato, no por ser malas.
- **Contract tests con respuestas reales.** Capturar el payload real destapó que Get on Board pone
  `"Remote"` en `countries`; leído como país, descartaba 62 de 239 ofertas.
- **Toda salida a la red tiene timeout**, también la conexión a PostgreSQL: sin `connect_timeout`,
  `/ready` tardaba 130 s con la base caída en vez de responder 503.
- **Degradar en vez de fallar.** Una consulta caída se informa en el resumen y en el log, se guarda
  lo que sí respondió y el ciclo sigue con las demás fuentes ([runbook](docs/runbooks/fuente-sin-datos.md)).
- **La UI es un cliente más de la API.** Corre en otro proceso y solo habla HTTP: el mismo backend
  sirve a n8n o a otro front, y la UI se puede reemplazar sin tocar el dominio.
- **Las imágenes con derechos de autor no entran al repo.** Los temas versionan sus colores y su CSS;
  las figuras se importan en local y, si faltan, el tema degrada a su paleta.
- **El embudo no contacta a nadie** ([ADR 0003](docs/adr/0003-embudo-comercial-sin-contacto-automatizado.md)):
  registra lo que la persona hizo y guarda datos mínimos del prospecto, con borrado real. El historial de
  etapas va en JSON dentro de la oportunidad (pocas filas, siempre se leen juntas).
- **El seguimiento registra, no envía** ([ADR 0004](docs/adr/0004-seguimiento-de-postulaciones.md)): la
  postulación guarda una foto de la oferta (sin FK, sobrevive a su vencimiento), el resumen cuenta eventos
  del historial en semanas de hora de Chile (un domingo 23:30 no cae en el lunes UTC) y la tasa de respuesta
  sin datos es `null`, no 0 %.
- **El contrato guarda lo pactado y el MRR sale del historial**
  ([ADR 0005](docs/adr/0005-contratos-de-mantencion-y-mrr.md)): el precio se copia al firmar, cada cambio lleva
  fecha efectiva que no puede ir hacia atrás y `mrr_en(día)` reproduce el historial, así el MRR de un mes pasado
  no cambia al editar el contrato de hoy. La capacidad avisa, no bloquea.
- **El CV no inventa nada** ([ADR 0006](docs/adr/0006-cv-y-carta-con-hechos-verificables.md)): los hechos salen
  solo de `perfil/perfil.yaml`, cada uno con id. La selección de logros es determinística; Claude solo reordena y
  redacta, cita los ids que usa y su texto pasa por `validar_redaccion()`, que rechaza cifras, tecnologías o ids
  que no estén en el perfil. Si Claude falla o el validador encuentra algo, se usa la plantilla y queda anotado
  el motivo. Al prompt no van el correo, el teléfono ni los enlaces. Cada versión se guarda con sus PDF (fpdf2,
  Python puro: igual en Windows, Docker y CI).
- **Gráficos en SVG desde el servidor, no ECharts:** NiceGUI importa `ui.echart` de forma perezosa y su módulo
  no llegaba al import map cuando el gráfico se creaba después de pedir los datos; el panel quedaba en blanco.
  El SVG es una función pura testeable y toma los colores del tema por variables CSS.
- **Oportunidades de fuentes oficiales, con el ticket como secreto**
  ([ADR 0007](docs/adr/0007-fuentes-de-oportunidades-y-scoring.md)): Mercado Público por su API (detalle de a uno,
  tope por ciclo, `10500` reintentable) y Get on Board freelance. El ticket no aparece en logs, errores ni URL
  guardadas, y no se guardan datos de los funcionarios compradores. Llevar una al embudo no contacta a nadie.
- **Cotizar es una función pura, como puntuar.** `cotizar(catalogo, seleccion)` da siempre lo mismo y avisa
  si la tarifa efectiva (total / horas en el peor caso) cae bajo tu mínimo. La oportunidad guarda la
  selección, no los montos: se recalcula con el catálogo vigente (la propuesta enviada es la que vale).
- **Cada fuente con sus condiciones** ([ADR 0008](docs/adr/0008-mas-fuentes-y-dedupe.md)): Remotive se consulta
  cada 6 horas como mínimo y se enlaza; Himalayas se atribuye y sus ofertas salen al vencer; los ATS solo para las
  empresas que eliges. RemoteOK quedó fuera. La misma vacante en varias fuentes se agrupa (no se borra) y una
  fuente que falla 3 ciclos seguidos descansa 30 minutos (circuit breaker).
- **Lista para exponerse, sin depender del VPS** ([ADR 0009](docs/adr/0009-exponer-la-api.md)): token Bearer
  comparado en tiempo constante (y la API se niega a arrancar sin él si `API_EXIGIR_TOKEN=true`), cupos por hora en
  las rutas que castigan a las fuentes o cuestan dinero, `/metrics` para alertar por síntoma (dato viejo, tasa de
  error) y un access log JSON con `correlation_id` en vez del de uvicorn. Al apagar, la recolección en curso termina
  antes de cerrar el cliente HTTP y la base. El aviso diario lo **lee** n8n (`GET /avisos/diario`) y lo manda él: la
  app sigue sin contactar a nadie.
- **Infraestructura como código, sin cambiar la app** ([ADR 0010](docs/adr/0010-infraestructura-como-codigo.md)):
  Kubernetes con Kustomize (sin Helm: un solo despliegue y overlays legibles), una réplica hasta que guardar y
  vencer sean seguros entre procesos, y el perfil real como Secret creado fuera de git. La protección de `main`
  vive en Terraform (ruleset, estado local como excepción documentada: un solo operador y sin secretos en el
  estado). Jenkins replica el CI para practicar un pipeline self-hosted; Actions sigue mandando.
- **Hexagonal desde el día uno.** Cada fuente es un adaptador detrás del mismo puerto: agregar una no
  toca el scoring ni la API, y los casos de uso se testean con fakes, sin red.

## Autor

**Nicolás Andrés Cano Leal**\
Backend Engineer → SRE | Python · Django · Kubernetes · Terraform · CI/CD

- LinkedIn: [linkedin.com/in/nicolasandrescl](https://www.linkedin.com/in/nicolasandrescl/)
- Portafolio: [nicolasandrescl.github.io](https://nicolasandrescl.github.io/)
- Correo: [nicolas.cano.leal@gmail.com](mailto:nicolas.cano.leal@gmail.com)

ApplyOps v0.15.0 · 5 de diciembre de 2026
