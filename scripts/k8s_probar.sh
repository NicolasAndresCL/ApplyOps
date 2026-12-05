#!/usr/bin/env bash
# Prueba de punta a punta del despliegue Kubernetes (deploy/k8s) en un k3s EFÍMERO dentro de Docker.
#   1) kubectl kustomize + kubeconform de cada overlay (sin clúster)
#   2) construye la imagen, levanta k3s, importa las imágenes, aplica el overlay local
#   3) espera los rollouts y comprueba /health, /ready, la UI vía Ingress, el token y las NetworkPolicy
#   4) SIEMPRE (trap) borra el contenedor k3s y sus volúmenes, falle lo que falle.
# Uso:  bash scripts/k8s_probar.sh [--solo-validar] [--sin-build]
# Requisitos: docker, kubectl (solo para `kubectl kustomize`), bash (Git Bash en Windows).
set -u
export MSYS_NO_PATHCONV=1   # Git Bash reescribiría rutas como /app o /etc al llamar a docker exec

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$RAIZ" || exit 1   # rutas RELATIVAS: kubectl.exe no entiende /c/... con MSYS_NO_PATHCONV=1
K8S="deploy/k8s"
NOMBRE="applyops-k3s-prueba"
K3S_IMAGEN="rancher/k3s:v1.34.1-k3s1"
KUBECONFORM_IMAGEN="ghcr.io/yannh/kubeconform:v0.8.0"
K8S_VERSION="1.34.1"
# Esquemas de CRDs (el Middleware de Traefik del overlay vps) desde el catálogo de datree.
CRD_SCHEMAS='https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
HTPASSWD_IMAGEN="httpd:2.4-alpine"
PUERTO_INGRESS="${K8S_PUERTO_INGRESS:-18081}"   # no choca con 8000/8080/5432/5433 de compose
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)"
IMAGEN="applyops:$VERSION"
SOLO_VALIDAR=0; SIN_BUILD=0
for a in "$@"; do
  case "$a" in
    --solo-validar) SOLO_VALIDAR=1 ;;
    --sin-build) SIN_BUILD=1 ;;
    *) echo "Argumento desconocido: $a" >&2; exit 2 ;;
  esac
done

FALLOS=0
K3S_CREADO=0   # solo se borra el k3s que levantó ESTA corrida (otra en paralelo no se toca)
CREADOS=()   # secretos.env generados por este script (se borran al salir)

ok()   { echo "  [OK]   $*"; }
mal()  { echo "  [FALLO] $*"; FALLOS=$((FALLOS + 1)); }
paso() { echo; echo "== $* =="; }
kc()   { docker exec -i "$NOMBRE" kubectl "$@"; }

limpiar() {
  paso "Limpieza"
  if [ "$K3S_CREADO" -eq 1 ]; then
    docker rm -f -v "$NOMBRE" >/dev/null 2>&1 && echo "  contenedor $NOMBRE eliminado (con sus volúmenes anónimos)"
  fi
  for f in "${CREADOS[@]:-}"; do [ -n "$f" ] && rm -f "$f" && echo "  borrado $f"; done
  docker ps -a --filter "name=$NOMBRE" --format '  quedan: {{.Names}}' | grep . || echo "  no queda ningún contenedor $NOMBRE"
}
trap limpiar EXIT

secreto_hex() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# secretos.env de cada overlay: si falta, se genera (valores aleatorios en local; de ejemplo en vps).
preparar_secretos() {
  local ov="$K8S/overlays/$1"
  [ -f "$ov/secretos.env" ] && return 0
  CREADOS+=("$ov/secretos.env")
  if [ "$1" = local ]; then
    {
      echo "POSTGRES_PASSWORD=$(secreto_hex)"
      echo "API_TOKEN=$(secreto_hex)$(secreto_hex)"          # 96 caracteres: pasa el mínimo de 32
      echo "UI_STORAGE_SECRET=$(secreto_hex)$(secreto_hex)"
      echo "ANTHROPIC_API_KEY="
      echo "MERCADOPUBLICO_TICKET="
    } > "$ov/secretos.env"
  else
    cp "$ov/secretos.env.example" "$ov/secretos.env"
  fi
}

# ---------------------------------------------------------------- 1) validación estática
paso "1) kustomize + kubeconform (k8s $K8S_VERSION)"
for ov in local vps; do
  preparar_secretos "$ov"
  if ! kubectl kustomize "$K8S/overlays/$ov" > "$K8S/.render-$ov.yaml" 2> "$K8S/.render-$ov.err"; then
    mal "kubectl kustomize overlays/$ov"; cat "$K8S/.render-$ov.err"; continue
  fi
  salida="$(docker run --rm -i "$KUBECONFORM_IMAGEN" -strict -summary -kubernetes-version "$K8S_VERSION" \
    -schema-location default -schema-location "$CRD_SCHEMAS" - < "$K8S/.render-$ov.yaml" 2>&1)"
  if [ $? -eq 0 ]; then ok "overlays/$ov: $(echo "$salida" | tail -1)"; else mal "kubeconform overlays/$ov"; echo "$salida"; fi
  rm -f "$K8S/.render-$ov.yaml" "$K8S/.render-$ov.err"
done
if [ "$SOLO_VALIDAR" -eq 1 ] || [ "$FALLOS" -gt 0 ]; then
  [ "$FALLOS" -gt 0 ] && echo "La validación falló: no se levanta el clúster."
  exit $((FALLOS > 0))
fi

# ---------------------------------------------------------------- 2) imagen y clúster
paso "2) imagen y k3s efímero ($K3S_IMAGEN)"
if [ "$SIN_BUILD" -eq 0 ] || ! docker image inspect "$IMAGEN" >/dev/null 2>&1; then
  docker build -q -t "$IMAGEN" . >/dev/null || { mal "docker build"; exit 1; }
fi
ok "imagen $IMAGEN lista"
# Si ya existe (otra corrida en curso o restos de una que murió sin limpiar), NO se borra: podría
# ser de otra persona o proceso. Se aborta y se dice cómo liberarlo.
if docker ps -a --format '{{.Names}}' | grep -qx "$NOMBRE"; then
  mal "ya existe un contenedor $NOMBRE (¿otra corrida?). Si es un resto: docker rm -f -v $NOMBRE"
  exit 1
fi
K3S_CREADO=1
docker run -d --name "$NOMBRE" --privileged \
  --tmpfs /run --tmpfs /var/run \
  -p "127.0.0.1:${PUERTO_INGRESS}:80" \
  "$K3S_IMAGEN" server --disable=metrics-server >/dev/null || { mal "docker run k3s"; exit 1; }

echo "  esperando al nodo..."
for i in $(seq 1 60); do
  kc get nodes 2>/dev/null | grep -q ' Ready' && break
  sleep 3
done
kc get nodes 2>/dev/null | grep -q ' Ready' && ok "nodo Ready" || { mal "el nodo no llegó a Ready"; docker logs --tail 30 "$NOMBRE"; exit 1; }

# k3s no ve el daemon de Docker: la imagen de la app se importa a su containerd (ctr usa el
# namespace k8s.io de k3s). PostgreSQL NO se importa: k3s la baja sola de Docker Hub
# (`docker save` de la imagen multi-arquitectura se colgó con el almacén containerd de Docker 29).
docker save "$IMAGEN" | docker exec -i "$NOMBRE" ctr images import - >/dev/null && ok "importada $IMAGEN" || mal "importar $IMAGEN"

echo "  esperando a Traefik..."
for i in $(seq 1 60); do
  kc -n kube-system get deploy traefik -o jsonpath='{.status.readyReplicas}' 2>/dev/null | grep -q 1 && break
  sleep 3
done

# ---------------------------------------------------------------- 3) despliegue
paso "3) kubectl apply -k overlays/local"
kubectl kustomize "$K8S/overlays/local" | kc apply -f - || { mal "apply"; exit 1; }
for r in statefulset/postgres deployment/api deployment/ui; do
  kc -n applyops rollout status "$r" --timeout=300s && ok "rollout $r" || mal "rollout $r"
done
kc -n applyops get pods -o wide
r="$(kc -n applyops get pods --no-headers -o custom-columns=R:.status.containerStatuses[*].restartCount | tr '
' ' ')"
echo "  reinicios por pod: $r"
for n in $r; do [ "$n" = 0 ] || { mal "algún contenedor se reinició ($r)"; break; }; done

if [ "$FALLOS" -gt 0 ]; then
  paso "Diagnóstico"
  kc -n applyops describe pods | tail -60
  for d in api ui; do echo "--- logs $d"; kc -n applyops logs deploy/$d --tail=40; done
  exit 1
fi

# ---------------------------------------------------------------- 4) comprobaciones
paso "4) comprobaciones"
# Código HTTP desde DENTRO del pod de la API (el Service no se publica fuera del clúster).
http_api() {  # $1 ruta, $2 token opcional
  kc -n applyops exec deploy/api -c api -- python -c "
import sys, urllib.request, urllib.error
req = urllib.request.Request('http://127.0.0.1:8000$1')
if '${2:-}': req.add_header('Authorization', 'Bearer ' + __import__('os').environ['API_TOKEN'])
try: print(urllib.request.urlopen(req, timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)
"
}
for ruta in /health /ready; do
  c="$(http_api "$ruta")"; [ "$c" = 200 ] && ok "API $ruta = $c" || mal "API $ruta = $c"
done
c="$(http_api /ofertas)"; [ "$c" = 401 ] && ok "API /ofertas sin token = 401" || mal "API /ofertas sin token = $c (esperado 401)"
c="$(http_api /ofertas token)"; [ "$c" = 200 ] && ok "API /ofertas con token = 200" || mal "API /ofertas con token = $c"

# UI a través del Ingress de Traefik, por el puerto publicado del host.
c=000
for i in $(seq 1 20); do
  c="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${PUERTO_INGRESS}/")"; [ "$c" = 200 ] && break; sleep 3
done
[ "$c" = 200 ] && ok "UI vía Ingress (127.0.0.1:${PUERTO_INGRESS}) = $c" || mal "UI vía Ingress = $c"

# NetworkPolicy: la UI NO debe llegar a PostgreSQL; la API sí.
conectar() {  # $1 deploy, $2 host:puerto -> imprime "abre" o "bloqueado"
  kc -n applyops exec "deploy/$1" -- python -c "
import socket
try: socket.create_connection(('${2%:*}', ${2#*:}), timeout=4); print('abre')
except OSError: print('bloqueado')
"
}
[ "$(conectar ui postgres:5432)" = bloqueado ] && ok "NetworkPolicy: ui -> postgres bloqueado" || mal "ui alcanzó postgres (la política no se aplica)"
[ "$(conectar api postgres:5432)" = abre ] && ok "NetworkPolicy: api -> postgres permitido" || mal "api no alcanza postgres"
[ "$(conectar ui api:8000)" = abre ] && ok "NetworkPolicy: ui -> api permitido" || mal "ui no alcanza la api"

# El ConfigMap/Secret llegaron bien y no hay secretos en claro en el ConfigMap.
n="$(kc -n applyops get cm -o yaml | grep -ci 'POSTGRES_PASSWORD\|API_TOKEN')"
[ "$n" = 0 ] && ok "ningún secreto en los ConfigMap" || mal "hay secretos en un ConfigMap"

# Aislamiento de fallos del Pod: no-root y raíz de solo lectura.
u="$(kc -n applyops exec deploy/api -c api -- id -u)"; [ "$u" = 999 ] && ok "API corre como uid $u" || mal "API corre como uid $u"
# Se comprueba en el spec del pod que corre (un `touch` que falla por permisos no lo probaría).
for d in api ui; do
  ro="$(kc -n applyops get pod -l app.kubernetes.io/name=$d \
    -o jsonpath="{.items[0].spec.containers[?(@.name=='$d')].securityContext.readOnlyRootFilesystem}")"
  [ "$ro" = true ] && ok "$d: readOnlyRootFilesystem=true en el pod" || mal "$d: readOnlyRootFilesystem=$ro"
done

# Basic auth de Traefik delante de la UI (el Middleware del overlay vps), probado de verdad: se
# aplica al Ingress local con un usuario de prueba y se exige 401 sin credenciales y 200 con ellas.
clave_ui="$(secreto_hex)"
docker run --rm "$HTPASSWD_IMAGEN" htpasswd -nbB prueba "$clave_ui" | head -1 > "$K8S/.users-prueba"
kubectl create secret generic applyops-ui-auth --from-file=users="$K8S/.users-prueba" \
  --dry-run=client -o yaml | kc -n applyops apply -f - >/dev/null
rm -f "$K8S/.users-prueba"
kc -n applyops apply -f - < "$K8S/overlays/vps/middleware-ui-auth.yaml" >/dev/null
kc -n applyops annotate ingress ui --overwrite \
  traefik.ingress.kubernetes.io/router.middlewares=applyops-ui-auth@kubernetescrd >/dev/null
c=000
for i in $(seq 1 20); do
  c="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${PUERTO_INGRESS}/")"; [ "$c" = 401 ] && break; sleep 2
done
[ "$c" = 401 ] && ok "UI con basic auth: sin credenciales = 401" || mal "UI con basic auth: sin credenciales = $c (esperado 401)"
# Las credenciales van por la config de curl en stdin (-K -), no con -u: así no quedan en la línea de
# comandos (visible en `ps`) y los escáneres de secretos no confunden la clave aleatoria con una real.
codigo_ui_con() {
  printf 'user = "%s"\n' "$1" | curl -s -o /dev/null -w '%{http_code}' -K - "http://127.0.0.1:${PUERTO_INGRESS}/"
}
c="$(codigo_ui_con "prueba:$clave_ui")"
[ "$c" = 200 ] && ok "UI con basic auth: con credenciales = 200" || mal "UI con basic auth: con credenciales = $c"
c="$(codigo_ui_con "prueba:$(secreto_hex)")"
[ "$c" = 401 ] && ok "UI con basic auth: clave errónea = 401" || mal "UI con basic auth: clave errónea = $c"

paso "Resultado"
if [ "$FALLOS" -eq 0 ]; then echo "  TODO EN VERDE"; else echo "  $FALLOS comprobación(es) fallaron"; fi
exit $((FALLOS > 0))
