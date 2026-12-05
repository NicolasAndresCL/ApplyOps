# Jenkins para ApplyOps

Controller Jenkins **local y reproducible** que ejecuta el `Jenkinsfile` de la raíz: el mismo CI que
`.github/workflows/ci.yml`, pero corrido por Jenkins.

## Por qué Jenkins además de GitHub Actions

- **Paridad demostrable.** El mismo pipeline (lint y tipos, tests con PostgreSQL, imagen que construye y
  arranca, validación de infraestructura) en dos motores prueba que el CI está definido por *qué verifica*
  y no por la herramienta.
- **Portafolio.** Jenkins sigue siendo el CI de muchas empresas; tener un `Jenkinsfile` declarativo, un controller
  como código (JCasC) y agentes Docker efímeros es una competencia que se puede mostrar.
- **Self-hosted.** Corre en tu máquina o en un servidor propio: sirve cuando hay que alcanzar red interna o no se
  quieren gastar minutos de runner hospedado.

GitHub Actions sigue siendo el CI **oficial** del repo (es lo que bloquea el merge de un PR). Jenkins es el
segundo motor, de verificación y aprendizaje.

## Arquitectura

```
Docker Desktop (VM)
├── applyops-jenkins-jenkins-1      <- controller (UI en 127.0.0.1:8090, JENKINS_HOME en volumen)
│       │  /var/run/docker.sock montado
│       ▼
├── contenedor efímero python:3.14-slim        (etapa «Lint y tipos»)
├── red + postgres:16-alpine + python:3.14-slim (etapa «Tests»: el sidecar vive solo durante la etapa)
├── proyecto compose applyops-ci-<n>           (etapa «Imagen»: db + api + ui, sin puertos publicados)
└── contenedores de una sola vez: kubectl, kubeconform, terraform (etapa «Validar infraestructura»)
```

- **El controller solo orquesta.** Lee el `Jenkinsfile`, decide el orden y lanza contenedores. Nada se instala en él
  salvo el CLI de Docker. Conserva 2 ejecutores porque *alguien* tiene que ejecutar los comandos `docker`; con un
  agente dedicado el controller pasaría a 0.
- **Los agentes son contenedores efímeros**: el build de hoy corre en el mismo entorno limpio que el de mañana.
- **Todo se define como código**: `Dockerfile` (Jenkins fijado + CLI de Docker + plugins), `plugins.txt` (versiones
  pinneadas), `casc.yaml` (usuario admin, sin asistente de instalación, job `applyops`), `docker-compose.yml`.
- **`compose.ci.yml`** es un override que usa solo la etapa «Imagen» (ver más abajo por qué).

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Controller: `jenkins/jenkins:2.580.3-lts-jdk21` + `docker-ce-cli` + plugins |
| `plugins.txt` | Plugins con versión fijada (`jenkins-plugin-cli`) |
| `casc.yaml` | Configuración como código (JCasC): admin desde variables de entorno y job `applyops` |
| `docker-compose.yml` | Levanta el controller (proyecto `applyops-jenkins`, puerto 8090, volumen `jenkins_home`) |
| `compose.ci.yml` | Override del stack de la app para correr bajo Jenkins (sin puertos ni bind mounts) |
| `.env.example` | Plantilla de variables; el `.env` real no se versiona |

## Riesgo del socket de Docker (socket montado vs. Docker-in-Docker)

El controller habla con el demonio de Docker del host montando `/var/run/docker.sock`. Eso es cómodo y rápido
(reutiliza la caché de imágenes), pero **quien controla el socket controla el demonio**: un `Jenkinsfile` malicioso
podría lanzar un contenedor privilegiado con el disco de la VM montado, es decir, equivale a **root en la VM de
Docker**. Además, los contenedores que lanza Jenkins son *hermanos* del controller, no hijos: por eso las rutas de
bind mount se resuelven en la VM y no en el controller (la razón de `compose.ci.yml`).

| Opción | Ventaja | Riesgo |
|---|---|---|
| **Socket montado (elegida)** | Simple, rápido, caché compartida | El pipeline puede tocar todo Docker; solo apto para un entorno local de pruebas |
| Docker-in-Docker (`docker:dind`) | Aísla las imágenes y contenedores del build | Exige `--privileged` (también peligroso), cache vacía, más lento y más piezas |
| Agente remoto con su propio Docker / rootless | Aísla de verdad | Más infraestructura |

Mitigaciones aplicadas: el puerto solo escucha en `127.0.0.1`, no hay registro de usuarios (`allowsSignup: false`),
solo los jobs que tú defines corren, y el repo se monta de solo lectura. **No expongas este controller a internet ni
lo compartas** sin pasar a un agente aislado.

## Guía paso a paso

Todos los comandos se corren en PowerShell, dentro de `C:\dev\projects\ApplyOps\infra\jenkins`
(prompt `PS>`). Se necesita Docker Desktop abierto.

> **Requisito del repo:** el job lee el `Jenkinsfile` **desde git**, y git solo ve lo *commiteado*. Antes de la
> prueba, el `Jenkinsfile`, `infra/jenkins/` y `compose.ci.yml` deben estar en un commit de la rama que vayas a probar.

### 1. Preparar las variables

```powershell
PS> Copy-Item .env.example .env
```

- **Qué hace:** copia la plantilla a `.env`, que está en `.gitignore` y nunca se sube.
- **Salida esperada:** ninguna.
- **Si falla:** `Cannot find path` significa que no estás en `infra\jenkins`; usa `cd` hasta ahí.

Edita `.env` con tu editor y cambia tres cosas:

- `JENKINS_ADMIN_PASSWORD`: una contraseña larga propia (con la de la plantilla, cualquiera que llegue al puerto entra).
- `JENKINS_REPO_LOCAL_RUTA`: la ruta de tu repo con barras normales, p. ej. `C:/dev/projects/ApplyOps`. Solo hace
  falta para probar una rama local (`JENKINS_REPO_URL=file:///repo-local`); con el repo de GitHub se puede omitir.
- `JENKINS_REPO_RAMA`: la rama a leer, p. ej. `*/feat/infra-jenkins-terraform-k8s` (o `*/main`).

### 2. Construir y levantar el controller

```powershell
PS> docker compose --env-file .env up -d --build --wait --wait-timeout 300
```

- `up -d`: crea e inicia los contenedores en segundo plano.
- `--build`: construye la imagen del controller (descarga Jenkins, instala el CLI de Docker y los plugins).
- `--wait`: no devuelve el control hasta que el healthcheck del contenedor esté en `healthy`.
- `--wait-timeout 300`: se rinde a los 300 s en vez de esperar para siempre.
- **Salida esperada:** termina con `Container applyops-jenkins-jenkins-1 Healthy`. La primera vez tarda unos 4 min
  (construcción) y las siguientes ~30 s.
- **Si sale distinto:** `required variable ... is missing` = falta una variable en `.env`; `port is already
  allocated` = el 8090 está ocupado, cambia `JENKINS_PUERTO_HOST`; `unhealthy` = mira `docker logs applyops-jenkins-jenkins-1`.

### 3. Entrar a la interfaz

Abre <http://127.0.0.1:8090>. Usuario `admin` (o el de `JENKINS_ADMIN_ID`) y la contraseña de tu `.env`. No hay
asistente de instalación: JCasC ya configuró todo. En el tablero verás el job **applyops**.

### 4. (Opcional) Validar el Jenkinsfile con el linter declarativo

Un comando por bloque, en este orden:

```powershell
PS> $pw = (Select-String -Path .env -Pattern '^JENKINS_ADMIN_PASSWORD=').Line.Split('=', 2)[1]
```

- Lee la contraseña del `.env` sin escribirla en pantalla. `Split('=', 2)` corta solo en el primer `=`, por si la
  contraseña contiene otro.

```powershell
PS> $cj = Join-Path $env:TEMP 'jenkins-cookies.txt'
```

- Ruta del archivo donde curl guardará la cookie de sesión.

```powershell
PS> $c = curl.exe -s -c $cj -u "admin:$pw" http://127.0.0.1:8090/crumbIssuer/api/json | ConvertFrom-Json
```

- Pide un *crumb* (token anti-CSRF ligado a la sesión). `-s` silencia la barra de progreso, `-c` guarda la cookie y
  `-u` manda usuario y contraseña. `curl.exe` (con extensión) evita el alias `curl` de PowerShell.

```powershell
PS> curl.exe -s -b $cj -u "admin:$pw" -H "$($c.crumbRequestField):$($c.crumb)" -F "jenkinsfile=<../../Jenkinsfile" http://127.0.0.1:8090/pipeline-model-converter/validate
```

- **Qué hace:** envía el `Jenkinsfile` al validador `/pipeline-model-converter/validate`, sin ejecutar nada. `-b`
  reenvía la cookie y `-H` el crumb.
- `-F "jenkinsfile=<archivo"`: el `<` hace que curl envíe el *contenido* del archivo como campo del formulario.
- **Salida esperada:** `Jenkinsfile successfully validated.`
- **Si sale distinto:** con errores de sintaxis lista línea y columna; con `No valid crumb` repite desde el tercer
  comando (el crumb solo vale para la sesión que lo pidió).

### 5. Correr el job

En la UI: **applyops → Build Now**, y abre el build en curso → **Console Output**.

- **Salida esperada:** aparece `#1` en el historial y el log avanza por las etapas.
- Por línea de comandos también se puede (`POST /job/applyops/build`), pero exige el *crumb* del paso 4: un `POST` con
  solo usuario y contraseña devuelve `403` (verificado). Para la primera vez, la UI es más simple.

Etapas y qué esperar:

| Etapa | Qué verifica | Duración aproximada |
|---|---|---|
| Lint y tipos | `ruff check`, `ruff format --check`, `mypy` | ~5 min (casi todo es `pip install` de las dependencias, sin caché de pip entre builds) |
| Tests | `pytest` con cobertura ≥ 80 % contra PostgreSQL 16 | ~5 min (pytest: 1156 tests en ~96 s, cobertura 97,9 %; el resto, `pip install`) |
| Imagen | `docker compose up --build --wait` y `curl` a `/health` y a la UI | ~1 min con caché de capas; más la primera vez |
| Validar infraestructura | `kustomize` + `kubeconform` (con los esquemas de CRDs para el Middleware de Traefik) y `terraform fmt/validate` + `tflint`, igual que el CI; **se salta** si las carpetas no existen | ~10 s (medido con fixtures; sin las carpetas, se salta) |

### 6. Bajar el controller

```powershell
PS> docker compose --env-file .env down -v
```

- `down`: detiene y borra el contenedor y la red del controller.
- `-v`: borra también el volumen `jenkins_home` (historial, plugins instalados, secretos). Sin `-v` se conserva y el
  próximo `up` retoma donde quedó.
- **Salida esperada:** `Container ... Removed`, `Volume ... Removed`.
- **Comprobar:** `docker ps -a --filter name=applyops` no debe mostrar nada del controller ni `applyops-ci-*`. Si
  queda algo de un build interrumpido: `docker rm -f` del contenedor y `docker network rm` de la red.

## Actualizar plugins

`plugins.txt` fija la versión de cada plugin (los 9 que se piden y sus dependencias resueltas). Para actualizar:
deja en el archivo solo los 9 nombres sin versión, reconstruye (`up -d --build`), lee las versiones resueltas con la
API (`/pluginManager/api/json?depth=1&tree=plugins[shortName,version]`, con `curl -g` para que los corchetes no se
interpreten como *globbing*) y vuelve a fijarlas. El archivo debe quedar en **UTF-8**: con otra codificación
`jenkins-plugin-cli` falla con `MalformedInputException`.

## Prueba local con un repositorio sin remoto: `ALLOW_LOCAL_CHECKOUT`

Jenkins bloquea por seguridad los checkouts desde `file://` (un job podría leer cualquier carpeta del controller).
Para probar una rama que aún no se pushea, `.env` trae `JENKINS_PERMITIR_REPO_LOCAL=true`, que pasa la propiedad
`-Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true` a la JVM. **Úsala solo en esta máquina de pruebas.** Con un
remoto de verdad (`JENKINS_REPO_URL=https://github.com/...`) déjala en `false`.

## Decisiones y trampas

- **`JENKINS_HOME` en volumen nombrado**, no en un bind mount de Windows: Jenkins abre miles de ficheros al
  arrancar y a través de la capa Windows ↔ VM tarda minutos en vez de segundos.
- **`compose.ci.yml`**: bajo el socket compartido, los `./perfil:/app/perfil:ro` del compose de la app se resolverían
  en la VM y montarían carpetas vacías; y los puertos publicados caen en la VM, donde el controller no los ve por
  `127.0.0.1`. El override quita ambos y la prueba de humo entra por la red interna del proyecto.
- **Las herramientas de infraestructura usan `--volumes-from $HOSTNAME`**: comparten el workspace del controller sin
  adivinar rutas de host (y funcionan con imágenes sin shell como `kubectl`).
- **Plugins pinneados**: los plugins desactualizados o con versión flotante son la causa nº 1 de builds rotos sin
  cambios en el código. Para actualizarlos, reconstruir y regenerar `plugins.txt` con `jenkins-plugin-cli --list`.
- **Ninguna credencial** en el `Jenkinsfile`: la contraseña de PostgreSQL del job es desechable. Si hiciera falta una
  real: credential store + `withCredentials`.
- **No tocar el contenedor `jenkins` de otros proyectos**: este controller usa proyecto (`applyops-jenkins`), volumen
  y puerto propios.
