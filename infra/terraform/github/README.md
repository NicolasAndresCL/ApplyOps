# Protección de `main` con Terraform

Infraestructura como código para **una sola cosa**: las reglas que protegen la rama `main` de
`NicolasAndresCL/ApplyOps`. Todo lo demás del repo (descripción, merges permitidos, Actions…) **no** lo
gestiona Terraform y se sigue tocando donde siempre.

## Qué exige `main` una vez aplicado

| Regla | Efecto |
|---|---|
| Pull Request obligatorio | Nada entra a `main` con `git push`; 0 aprobaciones (dev solo: GitHub no deja aprobar el PR propio) |
| 4 checks de estado | `Lint, formato y tipos`, `Tests contra PostgreSQL`, `Imagen Docker construye y arranca`, `Infraestructura como código` |
| Solo *squash merge* | Un commit por PR, historia lineal |
| Historia lineal | Sin commits de merge |
| Sin force-push | `non_fast_forward` |
| Sin borrado de `main` | `deletion` |
| Salida de emergencia | El rol *admin* (tú) puede saltarse las reglas **solo a través de un PR**, nunca con push directo |

## Decisiones y por qué

- **Rulesets (`github_repository_ruleset`) y no `github_branch_protection`.** Son el mecanismo vigente de
  GitHub: permiten `bypass_actors` con granularidad (saltar solo vía PR), fijar la app que emite cada check
  (`integration_id`), restringir los métodos de merge y exigir historia lineal en un solo objeto. La
  protección clásica no tiene bypass por PR: o `enforce_admins` te bloquea también a ti, o el admin
  puede hacer push directo.
- **Bypass del admin en lugar de `enforce_admins`.** Con un solo mantenedor, `enforce_admins` significa que
  si el CI cae (o un check queda mal nombrado) no puedes mergear un arreglo urgente. Con el bypass
  `pull_request` sigues dejando rastro en un PR y sigues sin poder reescribir `main`. Si prefieres
  disciplina total: `admin_puede_saltar_por_pr = false`.
- **`strict` (rama al día) desactivado por defecto** (`rama_al_dia = false`). Con un dev solo los PR casi
  nunca quedan desfasados, pero con varios abiertos (Dependabot) cada merge obligaría a actualizar y
  re-correr el CI de los demás (el job Docker es el lento). Actívalo si ves que un PR verde rompe `main`.
- **`integration_id = 15368`** (GitHub Actions): solo cuenta un check emitido por Actions; otra app no puede
  publicar un check homónimo para destrabar el merge.
- **No se gestiona `github_repository`.** Adoptar el repo entero mete en el plan cualquier ajuste manual
  (visibilidad, topics, merges) y un `apply` descuidado podría revertirlo o, peor, un `destroy` borrar el
  repo público. Acotar al ruleset reduce el radio de daño al mínimo.
- **Estado local, sin backend remoto (excepción a la norma de estado remoto con bloqueo).** Es un repo
  personal, un solo operador, sin cuenta en nube que mantener. El estado guarda únicamente la
  configuración del ruleset: **no contiene secretos** (el token entra por `GITHUB_TOKEN` y nunca se
  persiste). Si se pierde, se recupera con `terraform import` (ver más abajo). Debe estar en `.gitignore`.
  Si algún día hay más operadores o CI aplicando, migrar a un backend con bloqueo.

## Qué NO gestiona

El repositorio en sí, ramas/tags distintos del `main` por defecto, secretos y variables de Actions, Dependabot,
colaboradores, ni la ejecución de los workflows.

## Archivos

| Archivo | Contenido |
|---|---|
| `versions.tf` | `required_version ~> 1.14`, provider `integrations/github ~> 6.13` |
| `providers.tf` | Provider (token vía `GITHUB_TOKEN`) |
| `variables.tf` | Entradas con descripción y validación |
| `main.tf` | El ruleset |
| `outputs.tf` | `ruleset_id`, `checks_exigidos`, `url_reglas` |
| `.tflint.hcl` | Reglas de tflint (preset recomendado) |
| `.terraform.lock.hcl` | **Se versiona**: fija el provider (linux, windows, macOS arm64) |

## Antes de aplicar: orden importante

El check **`Infraestructura como código`** tiene que existir como job en `.github/workflows/ci.yml` y
haberse ejecutado al menos una vez **antes o junto con** el apply. Si aplicas sin él, todo PR queda
esperando para siempre un check que nadie publica (el único escape: el bypass de admin). Orden seguro:
PR que agrega el job y este directorio → CI verde → merge → recién entonces apply.

## Guía paso a paso

Se usa Terraform por Docker (no está instalado). Los comandos se corren **desde la raíz del repo**, en Git Bash
(`$`). `$D` es la ruta de Windows de este directorio.

### 1. Definir la ruta de trabajo

```bash
D="$(pwd -W)/infra/terraform/github"
```

`pwd -W` imprime la ruta estilo Windows (`C:/dev/...`), que Docker Desktop necesita para montar el volumen.
No imprime nada. Si luego Docker dice «invalid mount path», revisa `echo "$D"`: debe empezar con `C:/`.

### 2. Inicializar (descarga el provider)

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$D:/w" -w /w hashicorp/terraform:1.14.0 init
```

- `MSYS_NO_PATHCONV=1`: evita que Git Bash reescriba `/w` como ruta de Windows.
- `--rm`: borra el contenedor al terminar (no deja nada corriendo).
- `-v "$D:/w" -w /w`: monta el directorio como `/w` y trabaja ahí.
- `init`: baja `integrations/github` y valida el lock.

Esperado: `Terraform has been initialized successfully!`. Si dice que el lock no coincide, no lo borres:
alguien cambió el provider; revisa `git diff .terraform.lock.hcl`.

### 3. Plan (solo lectura)

```bash
MSYS_NO_PATHCONV=1 docker run --rm -e GITHUB_TOKEN="$(gh auth token)" -v "$D:/w" -w /w hashicorp/terraform:1.14.0 plan -input=false -out=tfplan
```

- `-e GITHUB_TOKEN="$(gh auth token)"`: pasa tu token de `gh` como variable del contenedor; `$( )` ejecuta
  el comando y sustituye su salida. El token no se escribe a disco ni se imprime.
- `-input=false`: nunca pregunta (falla en vez de colgarse).
- `-out=tfplan`: guarda el plan para aplicar **exactamente eso** (no se versiona: añade `tfplan` al `.gitignore`).

Esperado: `Plan: 1 to add, 0 to change, 0 to destroy.` y un solo recurso `github_repository_ruleset.main`.
**Cualquier `destroy` o `change` distinto: detente y revisa** (¿alguien creó a mano un ruleset? ver «Si ya
existe»). Si da `401`/`403`: el token no tiene permiso de administrar el repo; corre `gh auth status` y
`gh auth refresh -s repo`.

### 4. Revisar el plan línea por línea

Comprueba: los 4 nombres de checks idénticos a los `name:` de `ci.yml`, `squash` como único método,
`bypass_mode = "pull_request"`, `enforcement = "active"`.

### 5. Aplicar (lo hace el dueño, con el CI ya publicado)

```bash
MSYS_NO_PATHCONV=1 docker run --rm -e GITHUB_TOKEN="$(gh auth token)" -v "$D:/w" -w /w hashicorp/terraform:1.14.0 apply tfplan
```

Aplica el plan guardado, sin volver a preguntar (la revisión fue el paso 4). Esperado:
`Apply complete! Resources: 1 added` y los outputs. Verifica:

```bash
gh api repos/NicolasAndresCL/ApplyOps/rulesets --jq '.[] | {id,name,enforcement}'
```

Debe listar `proteger-main` con `active`. Después borra el plan: `rm "$D/tfplan"`.

### Si ya existe un ruleset o protección en `main`

Hoy (2026-12-05) no existe ninguno (`rulesets` devuelve `[]` y la protección clásica da 404). Si apareciera
uno a mano, impórtalo en vez de duplicarlo:

```bash
MSYS_NO_PATHCONV=1 docker run --rm -e GITHUB_TOKEN="$(gh auth token)" -v "$D:/w" -w /w hashicorp/terraform:1.14.0 import github_repository_ruleset.main ApplyOps:<ID>
```

`<ID>` sale de `gh api repos/NicolasAndresCL/ApplyOps/rulesets`. Luego repite el plan: debe mostrar solo las
diferencias que quieras corregir. Este mismo comando reconstruye el estado si pierdes `terraform.tfstate`.

### Si algo falla a medias

El apply de un solo recurso es atómico: o se crea o no. Si falla por un check/ID inválido, corrige la variable
y repite plan + apply. Si GitHub rechaza la regla por plan del repo, la API devuelve el motivo; no insistas.

### Cómo revertir

Opción A (sin Terraform, inmediata): desactiva el ruleset desde GitHub → *Settings → Rules*, o con
`gh api -X PUT repos/NicolasAndresCL/ApplyOps/rulesets/<ID> -f enforcement=disabled`
(Terraform lo detectará como *drift*; corrige con un plan). Opción B (declarativa): pon
`modo_aplicacion = "disabled"` y aplica, o `terraform destroy` (solo borra el ruleset; el repo no está en
el estado).

## Verificación local (lo mismo que hará el CI, sin credenciales)

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$D:/w" -w /w hashicorp/terraform:1.14.0 fmt -check -diff
```

`fmt -check` no escribe: sale con código ≠ 0 si algún archivo no está formateado (`-diff` muestra el cambio).

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$D:/w" -w /w hashicorp/terraform:1.14.0 validate
```

Requiere `init` previo (o `init -backend=false`). Esperado: `The configuration is valid.`

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$D:/data" -w /data ghcr.io/terraform-linters/tflint
```

Esperado: sin salida y código 0 (la primera vez corre antes `tflint --init` para bajar el plugin).
