# ApplyOps en Kubernetes (Kustomize)

Despliegue de ApplyOps (API + UI + PostgreSQL 16) en Kubernetes, pensado para **k3s** (el del VPS y el
efímero con que se prueba en Docker). Todo es declarativo y versionado: si un cambio no está en este
directorio, no existe.

| Dato | Valor |
|---|---|
| Versión de la imagen | `0.13.0` (un solo lugar: `images:` en `base/kustomization.yaml`) |
| Kubernetes validado | 1.34 (k3s `v1.34.1-k3s1`, kubeconform `v0.8.0`) |
| Herramienta | Kustomize (`kubectl kustomize` / `kubectl apply -k`) |
| Prueba automática | `bash scripts/k8s_probar.sh` |

## Qué hay en cada archivo

```text
deploy/k8s/
├── base/                          # lo común a todos los entornos
│   ├── namespace.yaml             # namespace `applyops` con Pod Security «restricted»
│   ├── serviceaccount.yaml        # SA dedicada, sin token montado
│   ├── config.env / ui.env        # config NO sensible → ConfigMaps con hash (configMapGenerator)
│   ├── postgres.yaml              # StatefulSet + PVC 5 Gi + Service headless
│   ├── api.yaml                   # Deployment (1 réplica, Recreate) + Service :8000
│   ├── ui.yaml                    # Deployment (1 réplica) + Service :8080
│   ├── ingress.yaml               # Ingress de la UI para Traefik
│   ├── networkpolicies.yaml       # denegar todo + permisos mínimos
│   └── kustomization.yaml         # une todo; etiquetas app.kubernetes.io/*; tag de la imagen
└── overlays/
    ├── local/                     # k3s en Docker: sin TLS, sin perfil real
    │   ├── kustomization.yaml
    │   └── secretos.env.example   # plantilla; el real `secretos.env` NO se versiona
    └── vps/                       # k3s del VPS
        ├── kustomization.yaml     # imagen del registro, token obligatorio, host + TLS, perfil
        ├── patch-perfil.yaml      # monta el perfil real desde un Secret
        ├── ingress-api.yaml       # la API publicada (solo con API_TOKEN)
        ├── middleware-ui-auth.yaml # basic auth de Traefik delante de la UI (Secret applyops-ui-auth)
        ├── networkpolicy-api-traefik.yaml
        └── secretos.env.example
```

## Decisiones y su porqué

**Una réplica de la API, estrategia `Recreate`.** El entrypoint de la imagen ejecuta
`alembic upgrade head` al arrancar y luego uvicorn. Con una sola réplica y `Recreate` nunca hay dos
pods a la vez, así que no hay dos migraciones concurrentes ni un pod nuevo migrando el esquema mientras
el viejo todavía lo sirve. Además `CLAUDE.md` advierte que **varias réplicas aún no son seguras**: los
candados anti-concurrencia de los recolectores y la caché de Remotive viven en memoria, y el upsert no
está pensado para escritores simultáneos. Costo: unos segundos sin API en cada despliegue (la UI sigue
sirviendo y la bandeja muestra el error de conexión). Para subir `replicas` habría que, primero, mover
las migraciones a un `Job` previo al rollout y, segundo, sacar los candados de la memoria del proceso.
Por la misma razón no hay `PodDisruptionBudget`: con una réplica un PDB de `minAvailable: 1` bloquearía
cada `kubectl drain`.

**Migraciones: se dejan en el entrypoint.** Un `initContainer` o un `Job` serían más correctos con N
réplicas, pero duplicarían el comando de arranque (`alembic upgrade head` ya es idempotente y está en
`docker-entrypoint.sh`) y se desincronizarían de compose. La `startupProbe` da hasta 60 s para que
terminen sin que la `liveness` mate el pod. Un `initContainer` (`esperar-bd`, con `pg_isready`) hace
de `depends_on: service_healthy`: sin él la API arrancaba antes que PostgreSQL y se reiniciaba 4 veces.

**Probes distintas.** `/health` (liveness y startup) solo prueba que el proceso responde; `/ready`
(readiness) consulta la base. Si PostgreSQL cae, la API sale del Service pero **no se reinicia en
bucle**. La UI no tiene `/ready`: usa `/`.

**Perfil real (datos personales).** `perfil/*.yaml` no se versiona ni entra en la imagen
(`.dockerignore`). En el overlay `vps` se crea **fuera de Kustomize** un Secret desde la carpeta local
y se monta en `/app/perfil-privado`, con las rutas `PERFIL_*_PATH` apuntando ahí. Se monta la carpeta
entera —incluidos los `*.example.yaml`— para que siga valiendo «si falta el real, se usa el ejemplo».
Es un Secret y no un ConfigMap porque contiene datos personales. En `local` no se monta nada: la app
usa los ejemplos de la imagen (y generar un CV responde 409 sin `perfil.yaml`, como en compose).

**Secretos.** `secretos.env` (no versionado) alimenta un `secretGenerator`; los pods lo leen con
`secretKeyRef`. Un Secret de Kubernetes es base64, **no cifrado**: por eso nunca va al repo.
`DATABASE_URL` se arma con `$(POSTGRES_PASSWORD)`: la contraseña debe ser alfanumérica (hex) porque
va dentro de una URL. El Secret lo genera el overlay y **lleva hash en el nombre**: cambiar un valor renombra el Secret,
cambia la plantilla del pod y fuerza el rollout. Ojo: cada overlay declara `namespace: applyops`; sin
eso el Secret nace sin namespace, kustomize no lo reconoce como el que referencian los pods (no
reescribe el nombre con hash) y los pods fallan con `CreateContainerConfigError`. Cuando haya un
gestor externo (Sealed Secrets / External Secrets) este archivo desaparece.

**NetworkPolicy.** Se parte de «denegar todo» (entrada y salida) y se abre solo lo necesario:
Traefik → UI:8080 · UI → API:8000 · API → PostgreSQL:5432 · API → Internet 80/443 (excepto redes
privadas) · todos → DNS. PostgreSQL solo acepta a la API. En `vps` Traefik también puede llegar a la
API (Ingress propio). Requiere un controlador de políticas: k3s trae kube-router.

**Seguridad del pod.** El namespace exige Pod Security `restricted`. Todos los contenedores: no-root
(`app` = uid 999 en la imagen; PostgreSQL alpine = uid 70), `drop: ALL`, sin escalada de privilegios,
seccomp `RuntimeDefault` y **raíz de solo lectura** con `emptyDir` donde hay que escribir (`/tmp`, la UI
en `/app/.nicegui`, PostgreSQL en `/var/run/postgresql`). `enableServiceLinks: false`: un Service llamado
`ui` o `api` inyectaría variables como `UI_PORT=tcp://…` que chocan con la configuración de la app.

Los `emptyDir` nacen con permisos 0777, así que el uid 999 escribe sin `fsGroup`. El de la UI guarda la
sesión de NiceGUI (el **tema elegido**): se pierde al recrear el pod y el tema vuelve al de por defecto.
Se acepta (es una preferencia de un solo usuario); un PVC para la UI lo resolvería si molesta.

**Acceso desde fuera (overlay `vps`).** La API se publica con su propio Ingress y **exige el token**
(`API_EXIGIR_TOKEN=true`: sin token no arranca). La UI no tiene login propio y llama a la API con el token
desde el servidor, así que va detrás de un **Middleware `basicAuth` de Traefik** (`ui-auth`, con el Secret
`applyops-ui-auth` creado a mano). `scripts/k8s_probar.sh` lo prueba en el k3s: 401 sin credenciales o con una
clave errónea, 200 con la correcta.

**Apagado.** `terminationGracePeriodSeconds: 75` en la API = `stop_grace_period: 75s` de compose
(30 s de `--timeout-graceful-shutdown` + 30 s de drenaje, en paralelo, con margen).

**Imagen.** Siempre con tag explícito (`applyops:0.13.0`), `IfNotPresent`. En `local` se importa a mano
en k3s; en `vps` el overlay cambia el nombre al de un registro (`newName`, **completar**).

## Probar en local (k3s efímero en Docker)

Requisitos: Docker Desktop corriendo y `kubectl` (solo se usa su subcomando `kustomize`).

Un comando hace todo y limpia al terminar, pase lo que pase:

```bash
bash scripts/k8s_probar.sh
```

- Qué hace: valida con kubeconform, construye `applyops:<versión>`, levanta `applyops-k3s-prueba`
  (contenedor `--privileged`, el Ingress sale por `127.0.0.1:18081`), importa las imágenes, aplica el
  overlay local, espera los rollouts y comprueba `/health`, `/ready`, el 401 sin token, la UI vía
  Ingress y las NetworkPolicy. Un `trap` borra el contenedor y los `secretos.env` que generó.
- Salida esperada: líneas `[OK]` y al final `TODO EN VERDE`; código de salida 0.
- Si sale distinto: el script imprime `describe` y logs de los pods. Los motivos típicos están en
  «Si algo falla». Variantes: `--solo-validar` (sin clúster, segundos) y `--sin-build` (reusa la imagen).

Solo la validación estática:

```bash
bash scripts/k8s_probar.sh --solo-validar
```

- Espera `Valid: 19, Invalid: 0` (local) y `Valid: 22, Invalid: 0` (vps). `-strict` rechaza campos
  desconocidos, lo que atrapa errores de tipeo en los YAML.

## Desplegar en el VPS

Prompt `$` en el VPS (k3s ya instalado) salvo donde se indique. Los pasos 1–2 pueden hacerse en tu
equipo con `kubectl` apuntando al VPS.

**1. La imagen ya está en el registro.** El workflow `Imagen` (`.github/workflows/imagen.yml`) la publica sola al
empujar el tag `vX.Y.Z`: `ghcr.io/nicolasandrescl/applyops:X.Y.Z`, la misma versión que fija `images:` en la base.
Sube un único build solo por digest, lo baja, comprueba que la versión dentro coincide con el tag, que no lleva el
perfil real ni `.env` y que no corre como root, y recién entonces le pone la etiqueta (con procedencia y SBOM). Una
versión publicada no se reescribe: si la etiqueta ya existe, el workflow falla. **Solo `linux/amd64`**: si el VPS
fuera ARM (`uname -m` = `aarch64`), hay que agregar `linux/arm64` en `PLATAFORMA` y QEMU al workflow. Para un tag anterior al workflow (en tu equipo,
Git Bash `$`):

```bash
gh workflow run imagen.yml -f tag=v0.13.0
```

- `gh workflow run` dispara un workflow con `workflow_dispatch`; `-f tag=…` le pasa el input. Construye **el commit
  del tag**, no `main`. Sigue el progreso con `gh run watch`.

```bash
docker manifest inspect ghcr.io/nicolasandrescl/applyops:0.13.0 >/dev/null && echo publicada
```

- `docker manifest inspect` pide al registro la descripción de la imagen sin bajarla. **Esperado:** `publicada`.
  Si dice `unauthorized` o `manifest unknown` sin haber hecho `docker login`, el paquete quedó **privado**: GHCR
  hereda los permisos del repo pero no siempre su visibilidad. Hazlo público una vez en GitHub → tu perfil →
  *Packages* → `applyops` → *Package settings* → *Change visibility* (el código ya es público), o crea un
  `imagePullSecret` en el clúster si prefieres mantenerlo privado.
- **No construyas y subas la imagen a mano desde tu equipo**: el workflow garantiza que lo publicado es exactamente
  el commit del tag y la imagen verificada. (El `.dockerignore` igual deja fuera los YAML de `perfil/`, a cualquier
  profundidad, salvo los `.example`, y todo `.env`.)
- En la página del paquete pueden aparecer versiones **sin etiqueta**: son digests subidos que no pasaron las
  comprobaciones (o de una corrida cortada). Nada las referencia por nombre; se pueden borrar desde *Package settings*.

**2. Completar el overlay** `overlays/vps/`: `newName` de la imagen (ya apunta a GHCR; cámbialo solo si usas otro registro), los dos hosts
`applyops.COMPLETAR.example` / `api.applyops.COMPLETAR.example` (en `kustomization.yaml` e
`ingress-api.yaml`) y los nombres de los Secrets TLS.

**3. Crear los secretos locales** (no se versionan):

```bash
cp deploy/k8s/overlays/vps/secretos.env.example deploy/k8s/overlays/vps/secretos.env
```

- Edita el archivo: contraseña de PostgreSQL en hex (`python -c "import secrets; print(secrets.token_hex(16))"`),
  `API_TOKEN` y `UI_STORAGE_SECRET` de ≥ 32 caracteres (`secrets.token_urlsafe(32)`). Con
  `API_EXIGIR_TOKEN=true` la API **no arranca** si `API_TOKEN` está vacío.

**4. Crear el namespace** (el Secret del perfil lo necesita antes del apply):

```bash
kubectl create namespace applyops
```

- Si luego `apply` avisa de una anotación ausente en el namespace, es normal y se puede ignorar.

**5. Subir el perfil real:**

```bash
kubectl -n applyops create secret generic applyops-perfil --from-file=perfil/
```

- `--from-file=perfil/` guarda cada archivo de la carpeta como una clave. Salida: `secret/applyops-perfil created`.
  Para actualizarlo: `kubectl -n applyops create secret generic applyops-perfil --from-file=perfil/ --dry-run=client -o yaml | kubectl apply -f -`.
- **Ojo al actualizarlo:** la API lee el perfil **al arrancar** y este Secret tiene nombre fijo, así que cambiarlo
  no reinicia nada. Después de actualizarlo, reinicia la API:
  `kubectl -n applyops rollout restart deployment/api` (`rollout restart` cambia una anotación del template y
  Kubernetes recrea el pod; con `Recreate`, la API se corta unos segundos).

**5b. Usuario y clave para entrar a la UI** (basic auth de Traefik, obligatorio). La UI usa el token de
la API desde el servidor: sin esta capa, cualquiera con el dominio vería tu CV y tus postulaciones. En tu
equipo, en Git Bash (`$`):

```bash
docker run --rm httpd:2.4-alpine htpasswd -nbB nicolas 'UNA-CLAVE-LARGA' > ui.htpasswd
```

- `htpasswd` es la herramienta de Apache para generar credenciales; se usa desde su imagen para no instalar nada.
- `-n` imprime en pantalla en vez de escribir un archivo de Apache, `-b` toma la clave del argumento y `-B`
  usa **bcrypt** (el hash que Traefik acepta y el más resistente). `>` guarda la línea en `ui.htpasswd`.
- **Esperado:** una línea `nicolas:$2y$05$…`. Usa una clave nueva y larga (un gestor de contraseñas); el comando
  queda en el historial de la shell, así que bórralo después (`history -d <n>`) o usa `-i` para leerla de stdin.

```bash
kubectl -n applyops create secret generic applyops-ui-auth --from-file=users=ui.htpasswd
```

- `--from-file=users=…` crea la clave `users`, que es la que lee el Middleware `ui-auth`
  (`overlays/vps/middleware-ui-auth.yaml`). **Esperado:** `secret/applyops-ui-auth created`.
- Borra `ui.htpasswd` después (`rm ui.htpasswd`): tiene el hash de tu clave.
- **Si falta este Secret**, Traefik responde 500 en la UI (el Middleware no encuentra a quién validar): eso es
  más seguro que dejarla abierta. Para cambiar la clave, repite los dos comandos con
  `--dry-run=client -o yaml | kubectl apply -f -` al final del segundo.

**6. Certificados TLS** (si no usas cert-manager):

```bash
kubectl -n applyops create secret tls applyops-tls --cert=fullchain.pem --key=privkey.pem
```

- Repite para `applyops-api-tls`. Sin el Secret, Traefik sirve su certificado por defecto (aviso en el navegador).

**7. Revisar y aplicar:**

```bash
kubectl kustomize deploy/k8s/overlays/vps | less
```

- Lee lo que se va a crear antes de aplicar (nombres, imagen, hosts).

```bash
kubectl apply -k deploy/k8s/overlays/vps
```

- `-k` = «construye con Kustomize y aplica». Salida: una línea `created` por recurso.
- Necesita los CRD de Traefik (el `Middleware`): k3s los trae. En otro clúster sin Traefik, el apply falla con
  `no matches for kind "Middleware"`.

**8. Esperar el despliegue:**

```bash
kubectl -n applyops rollout status deployment/api --timeout=300s
```

- Espera `successfully rolled out`. Repetir con `deployment/ui` y `statefulset/postgres`. Si se queda
  esperando, ver «Si algo falla».

**9. Comprobar:**

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://api.applyops.COMPLETAR.example/ready
```

- Espera `200`. Sin `Authorization: Bearer <API_TOKEN>`, cualquier otra ruta responde `401`.

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://applyops.COMPLETAR.example/
```

- **Espera `401`** (la UI pide usuario y clave). Si da `200`, la UI quedó **abierta**: revisa que el Ingress
  tenga la anotación `router.middlewares` (`kubectl -n applyops get ingress ui -o yaml`) antes de seguir.
  Con `-u nicolas:<clave>` debe dar `200`.

**Actualizar a otra versión:** cambia el tag en `base/kustomization.yaml` (y la etiqueta `version`),
sube la imagen y repite 7–8. **Volver atrás:** `kubectl -n applyops rollout undo deployment/api`
(las migraciones de Alembic no se deshacen solas: solo sirve si el cambio de esquema es compatible).

**Cambiar un secreto:** edita `secretos.env` y repite el paso 7 (`apply -k`): el Secret nuevo tiene otro
hash, así que API y UI se reinician solos. Dos cosas más:

- **El Secret viejo no se borra solo** (`apply -k` no elimina lo que dejó de estar en el render): sigue en el
  namespace con el token anterior. Después de que el rollout termine, lista los Secrets y borra los viejos:

  ```bash
  kubectl -n applyops get secrets -l '!kubernetes.io/service-account.name' --sort-by=.metadata.creationTimestamp
  ```

  - `--sort-by` los ordena del más viejo al más nuevo: los `applyops-secretos-<hash>` que no son el último son
    los anteriores. Comprueba cuál usa el pod (`kubectl -n applyops get deploy api -o yaml | grep applyops-secretos`)
    y borra los demás con `kubectl -n applyops delete secret applyops-secretos-<hash-viejo>`.

- **`POSTGRES_PASSWORD`**: la base **conserva la clave vieja** (se fija al inicializar el volumen). El orden
  seguro es: (1) anota la clave vieja; (2) `ALTER USER applyops PASSWORD '<nueva>'` desde
  `kubectl -n applyops exec -it postgres-0 -- psql -U applyops`; (3) de inmediato, `apply -k` con la nueva en
  `secretos.env`. Entre (2) y el fin del rollout la API no conecta: es un corte de segundos. **Si el `apply`
  falla**, la API queda con la clave vieja y la base con la nueva: vuelve atrás con
  `ALTER USER applyops PASSWORD '<vieja>'` y la API se recupera sola (vuelve a reintentar la conexión).

## Si algo falla

| Síntoma | Causa habitual | Qué hacer |
|---|---|---|
| `CreateContainerConfigError` | Falta el Secret o una clave (`secretos.env` incompleto) | `kubectl -n applyops describe pod <pod>`: el evento dice qué clave falta |
| API en `Init:0/1` | `esperar-bd` aún no ve PostgreSQL (¿`postgres-0` listo? ¿NetworkPolicy?) | `kubectl -n applyops logs deploy/api -c esperar-bd` |
| API reiniciando al arrancar | Migración fallando o contraseña de BD incorrecta | `kubectl -n applyops logs deploy/api --previous` |
| API `Running` pero `0/1` | `/ready` falla: no llega a PostgreSQL | `kubectl -n applyops get pods`; revisar `postgres-0` y las NetworkPolicy |
| `ImagePullBackOff` | Tag no existe en el registro / falta credencial | Revisar `newName`/tag; en local, reimportar la imagen |
| UI `Running` pero vacía | La API no responde o `API_TOKEN` distinto en UI y API | Mismo `secretos.env` para ambos; reiniciar la UI |
| Pod rechazado por PSA | Un manifiesto perdió `runAsNonRoot`/`drop: ALL` | El evento lo indica; restaurar el `securityContext` |
| UI responde 500 en el VPS | Falta el Secret `applyops-ui-auth` o no tiene la clave `users` | Paso 5b; `kubectl -n applyops describe middleware ui-auth` |
| UI responde 200 sin pedir clave en el VPS | El Ingress perdió la anotación `router.middlewares` | **Urgente**: revisar el patch del overlay `vps` y reaplicar |
| El tema elegido vuelve al de por defecto | `/app/.nicegui` es un `emptyDir`: se borra al recrear el pod de la UI | Limitación conocida (ver «Decisiones»); se vuelve a elegir |

## Respaldo de la base

```bash
kubectl -n applyops exec postgres-0 -- pg_dump -U applyops applyops > respaldo.sql
```

- Vuelca la base a un archivo local (la redirección `>` ocurre en tu shell, no en el pod). Un PVC no es
  un respaldo: si se borra el namespace con `kubectl delete ns`, el volumen se va con él.
