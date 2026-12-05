# ADR 0010 — Infraestructura como código: Kubernetes, Terraform y Jenkins

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto

El hito 6 lleva ApplyOps a un servidor. La app ya está lista para exponerse (ADR 0009), pero el despliegue sigue
bloqueado por la RAM del VPS (~1,5 GiB libres). Mientras tanto se puede dejar escrito, versionado y **probado** todo lo
que no depende de esa máquina:

1. **Cómo corre en un clúster**: el VPS tendrá k3s (Traefik incluido), y la misma descripción tiene que servir para
   probar en local.
2. **Cómo se protege `main`**: el repo es público y la regla «solo por PR con el CI en verde» se cumplía por
   disciplina, sin nada que la hiciera cumplir.
3. **Un pipeline self-hosted**: Jenkins es parte del stack que se busca en las ofertas (perfil DevOps/SRE) y conviene
   tener la paridad con GitHub Actions probada, no solo escrita.

Las tres cosas tenían que verificarse de verdad en el Lenovo, que no tiene Terraform, kind ni Java: solo Docker.

## Decisión

### Kubernetes (`deploy/k8s/`)

- **Kustomize, sin Helm.** Un solo despliegue con dos variantes (`local`, `vps`): los overlays se leen como YAML
  plano y `kubectl` ya trae Kustomize. Helm se justificaría si el chart lo instalaran terceros.
- **Una réplica de la API con estrategia `Recreate`.** Las migraciones corren en el entrypoint (`alembic upgrade
  head`), igual que en Compose; con `RollingUpdate` dos pods migrarían a la vez. Además, guardar y vencer ofertas,
  los candados de recolección, la caché de Remotive y los límites de frecuencia son por proceso (ver «Varias
  réplicas» en `pendientes.md`). Sin PodDisruptionBudget: con una réplica bloquearía el `drain` del nodo.
- **Un initContainer `pg_isready`** reemplaza al `depends_on: service_healthy` de Compose: sin él la API reiniciaba
  varias veces mientras el nodo bajaba la imagen de PostgreSQL.
- **Probes distintas**: `startupProbe` y liveness a `/health` (el proceso vive), readiness a `/ready` (consulta la
  base). Un PostgreSQL caído saca a la API del Service sin reiniciarla.
- **Seguridad por defecto**: namespace con Pod Security `restricted`, no-root (uid 999 la app, 70 PostgreSQL),
  `drop ALL`, seccomp `RuntimeDefault`, raíz de solo lectura con `emptyDir` donde hace falta escribir
  (`/tmp`, `/app/.nicegui`, el socket de PostgreSQL), ServiceAccount sin token y `enableServiceLinks: false` (un
  Service llamado `ui` o `postgres` inyectaría variables como `UI_PORT=tcp://…` que pisan la configuración).
- **La UI va detrás de `basicAuth` de Traefik en el VPS** (Middleware `ui-auth`, Secret creado a mano con una
  línea htpasswd bcrypt). La UI no tiene login y llama a la API con el token desde el servidor: publicarla sin
  esa capa expondría el CV y las postulaciones y dejaría generar documentos con la key de Claude. Lo detectó la
  revisión de Sourcery en el PR #20; `scripts/k8s_probar.sh` lo prueba (401 sin credenciales, 200 con ellas).
- **NetworkPolicy de mínimo acceso**: todo denegado; se abre Traefik→UI, UI→API, API→PostgreSQL, la API a Internet
  por 80/443 (sin redes privadas) y DNS.
- **Secretos y perfil fuera de git**: `secretGenerator` desde un `secretos.env` no versionado (hay un `.example`), y
  el perfil real como Secret creado con `kubectl create secret generic --from-file=perfil/` (son datos personales:
  Secret y no ConfigMap).
- **Versión en un solo lugar** (`images:` de la base), sincronizada por `tests/test_version.py`.

### Terraform (`infra/terraform/github/`)

- **Solo el ruleset de `main`**, no el recurso `github_repository`: gestionar el repo entero arriesga que un `apply`
  descuidado revierta ajustes hechos a mano o, en el peor caso, lo borre.
- **Ruleset y no la protección clásica**: permite que el admin se salte las reglas **solo vía PR** (salida de
  emergencia sin push directo), fijar que cada check lo emita GitHub Actions (`integration_id = 15368`, verificado
  en los check-runs reales de `main`) y limitar el merge a squash.
- **Exige**: PR con 0 aprobaciones (un dev solo no puede aprobar su propio PR), los 4 checks del CI por su `name:`,
  sin force-push ni borrado. Sin «rama al día» (`strict`): con PR de Dependabot abiertos obligaría a re-correr el
  job Docker en cada merge; se activa con una variable.
- **Estado local gitignored, como excepción documentada** a la norma de estado remoto con bloqueo: un solo operador,
  sin nube y el estado no guarda secretos (el token entra por `GITHUB_TOKEN`); se reconstruye con `import`. Con un
  segundo operador o un CI que aplique, se migra a un backend con bloqueo.
- **Terraform en Docker** (`hashicorp/terraform:1.14.0`), con el lock de proveedores versionado para linux, windows
  y darwin.

### Jenkins (`Jenkinsfile`, `infra/jenkins/`)

- **Mismas etapas que Actions**, de lo rápido a lo lento: lint y tipos → tests con PostgreSQL como contenedor en una
  red propia → la imagen construye y arranca (Compose con nombre de proyecto propio y **sin puertos publicados**) →
  validación de Kubernetes y Terraform. Agentes Docker efímeros, `disableConcurrentBuilds`, timeout y JUnit.
- **Controller reproducible**: imagen con plugins de versión fijada, JCasC (admin desde variables de entorno, sin
  setup wizard, job `applyops` definido como código), escuchando solo en `127.0.0.1:8090`.
- **Socket de Docker montado, no Docker-in-Docker**: equivale a root sobre la VM de Docker Desktop. Se acepta porque
  el controller es local y no recibe código ajeno; en un servidor compartido habría que usar DinD o agentes aparte.
- **Actions sigue siendo el CI que decide el merge** (el ruleset exige sus checks); Jenkins no publica estados en
  GitHub.

## Consecuencias

- El despliegue en el VPS queda reducido a completar los `COMPLETAR` del overlay `vps` (hosts, TLS, registro de la
  imagen) y correr los comandos de su guía. Respaldos programados, el flujo de n8n y Prometheus siguen pendientes.
- k3s consume ~500 MB más que Compose: con la RAM actual del VPS, Compose sigue siendo la opción más liviana.
  Ambos caminos quedan disponibles.
- El CI suma un job en paralelo con el lint, de unos 30 segundos.
- Escalar a varias réplicas exige antes un upsert `ON CONFLICT`, migraciones como Job aparte y límites compartidos.
- Cambiar el `name:` de un job del CI sin actualizar `checks_requeridos` y aplicar deja todos los PR bloqueados.

## Alternativas descartadas

- **Helm**: más indirección (plantillas y valores) para un solo despliegue.
- **Migraciones como Job o initContainer**: duplicaría el comando del entrypoint y se desincronizaría de Compose; se
  revisará al escalar.
- **Proteger `main` con un clic en GitHub o con `gh api`**: funciona, pero no queda versionado, revisado ni
  reaplicable.
- **Terraform para el VPS** (droplet, DNS, firewall): el proveedor y el plan del VPS nuevo aún no se deciden; se
  agregará como otro módulo en `infra/terraform/` cuando existan.
- **Docker-in-Docker para Jenkins**: aísla mejor, pero exige un contenedor privilegiado con TLS y caché propia, sin
  ganancia real en un controller local.
