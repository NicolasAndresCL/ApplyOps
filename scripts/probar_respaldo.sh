#!/usr/bin/env bash
# Prueba de restauración de los respaldos (deploy/respaldos): un respaldo que nunca se restauró no
# está probado. Corre local (Git Bash con Docker) y en el CI, en un PostgreSQL desechable:
#
#   1. Siembra datos con los tipos que usa ApplyOps (JSON, bytea de los PDF, timestamptz, booleanos,
#      texto con acentos, secuencias, índice y FK).
#   2. Respalda 3 veces con RESPALDOS_CONSERVAR=2: deben quedar 2 respaldos, cada uno con su .sha256,
#      y el archivo de métricas para node_exporter.
#   3. Borra la base, la recrea vacía y restaura el último respaldo.
#   4. Compara una huella por tabla (md5 de todas sus filas) y el esquema completo: deben ser iguales.
#   5. Casos negativos: sin CONFIRMAR=si no restaura, y un respaldo corrupto no pasa el checksum.
#
# Contenedor con nombre propio y `trap` que lo borra aunque algo falle (nunca queda nada arriba).
#
# Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash: no convertir las rutas del contenedor a rutas de Windows

# La misma imagen que la base de docker-compose.yml: se prueba con el pg_dump que de verdad corre.
IMAGEN="${IMAGEN_POSTGRES:-postgres:16-alpine}"
NOMBRE="applyops-prueba-respaldo-$$"
# Ruta del host para `docker cp`: en Git Bash, `pwd -W` (C:/…); en Linux, `pwd`.
RAIZ="$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })"

limpiar() { docker rm -f "$NOMBRE" > /dev/null 2>&1 || true; }
trap limpiar EXIT

# En el contenedor: variables de libpq para los scripts y psql sin pedir clave.
en_pg() { docker exec -i -e PGUSER=applyops -e PGDATABASE=applyops -e PGHOST=localhost "$@"; }
psql_q() { en_pg "$NOMBRE" psql -v ON_ERROR_STOP=1 -qAt; }  # el SQL llega por stdin

echo "== PostgreSQL desechable ($IMAGEN)"
docker run -d --name "$NOMBRE" -e POSTGRES_USER=applyops -e POSTGRES_PASSWORD=prueba \
  -e POSTGRES_DB=applyops "$IMAGEN" > /dev/null
for _ in $(seq 1 60); do
  # pg_isready por TCP: el socket local responde antes de que el servidor definitivo acepte.
  docker exec "$NOMBRE" pg_isready -h localhost -U applyops -d applyops > /dev/null 2>&1 && break
  sleep 1
done
docker exec "$NOMBRE" pg_isready -h localhost -U applyops -d applyops > /dev/null
docker cp "$RAIZ/deploy/respaldos" "$NOMBRE:/scripts"

echo "== Siembra"
psql_q <<'SQL'
CREATE TABLE prospectos (id text PRIMARY KEY, empresa text NOT NULL);
CREATE TABLE ofertas (
  clave text PRIMARY KEY, titulo text NOT NULL, componentes json NOT NULL,
  idioma_inferido boolean NOT NULL DEFAULT false, vista_en timestamptz NOT NULL,
  prospecto_id text REFERENCES prospectos(id)
);
CREATE INDEX ix_ofertas_vista ON ofertas (vista_en);
CREATE TABLE documentos (id serial PRIMARY KEY, pdf bytea NOT NULL);
INSERT INTO prospectos VALUES ('p1', 'Ñandú Logística SpA');
INSERT INTO ofertas
SELECT 'f:' || i, 'Desarrollador/a «backend» ' || i, json_build_object('stack', i, 'detalle', 'año ñ'),
       i % 2 = 0, timestamptz '2026-12-05 03:00:00-03' + i * interval '1 hour',
       CASE WHEN i % 10 = 0 THEN 'p1' END
FROM generate_series(1, 500) AS i;
INSERT INTO documentos (pdf) SELECT decode(md5(i::text) || '00ff', 'hex') FROM generate_series(1, 50) AS i;
SQL

huella() {
  psql_q <<'SQL'
SELECT string_agg(format('%s %s', t.relname, t.huella), E'\n' ORDER BY t.relname) FROM (
  SELECT 'ofertas' AS relname, md5(string_agg(o::text, '|' ORDER BY o.clave)) AS huella FROM ofertas o
  UNION ALL SELECT 'documentos', md5(string_agg(d::text, '|' ORDER BY d.id)) FROM documentos d
  UNION ALL SELECT 'prospectos', md5(string_agg(p::text, '|' ORDER BY p.id)) FROM prospectos p
  UNION ALL SELECT 'secuencia', last_value::text FROM documentos_id_seq
) AS t;
SQL
  # El esquema completo (tablas, índices, FK), sin comentarios ni líneas en blanco. Desde la 16.10,
  # pg_dump abre y cierra con `\restrict <clave>` ALEATORIA (defensa contra inyección): se descarta.
  en_pg "$NOMBRE" pg_dump --schema-only --no-owner --no-privileges \
    | grep -v -e '^--' -e '^$' -e '^\\restrict ' -e '^\\unrestrict ' | md5sum
}
antes="$(huella)"

echo "== Respaldar 3 veces, conservando 2"
for _ in 1 2 3; do
  en_pg -e RESPALDOS_DIR=/respaldos -e RESPALDOS_CONSERVAR=2 -e RESPALDOS_METRICAS=/respaldos/applyops.prom \
    "$NOMBRE" sh /scripts/respaldar.sh
  sleep 1  # nombres con resolución de segundos
done
quedan="$(docker exec "$NOMBRE" sh -c 'ls /respaldos/applyops-*.dump | wc -l' | tr -d ' ')"
[ "$quedan" = 2 ] || { echo "FALLA: la rotación dejó $quedan respaldos (se esperaban 2)"; exit 1; }
docker exec "$NOMBRE" sh -c 'cd /respaldos && sha256sum -c applyops-*.dump.sha256' > /dev/null
docker exec "$NOMBRE" grep -q '^applyops_respaldo_ultimo_ok_timestamp_seconds [0-9]' /respaldos/applyops.prom
ultimo="$(docker exec "$NOMBRE" sh -c 'ls /respaldos/applyops-*.dump | sort | tail -n 1')"

echo "== Sin CONFIRMAR=si no se toca nada"
if en_pg "$NOMBRE" sh /scripts/restaurar.sh "$ultimo" > /dev/null 2>&1; then
  echo "FALLA: restauró sin confirmación"; exit 1
fi

echo "== Respaldo corrupto: el checksum lo frena"
docker exec "$NOMBRE" sh -c "cp '$ultimo' /tmp/roto.dump && cp '$ultimo.sha256' /tmp/roto.dump.sha256 \
  && sed -i 's/applyops-[^ ]*\.dump/roto.dump/' /tmp/roto.dump.sha256 && printf x >> /tmp/roto.dump"
if en_pg -e CONFIRMAR=si "$NOMBRE" sh /scripts/restaurar.sh /tmp/roto.dump > /dev/null 2>&1; then
  echo "FALLA: restauró un respaldo corrupto"; exit 1
fi

echo "== Borrar la base y restaurar el último respaldo"
en_pg -e PGDATABASE=postgres "$NOMBRE" dropdb applyops
en_pg -e PGDATABASE=postgres "$NOMBRE" createdb applyops
en_pg -e CONFIRMAR=si "$NOMBRE" sh /scripts/restaurar.sh "$ultimo"
despues="$(huella)"

if [ "$antes" != "$despues" ]; then
  echo "FALLA: la base restaurada no es igual a la original"
  diff <(echo "$antes") <(echo "$despues") || true
  exit 1
fi
echo "OK: respaldo, rotación, checksum y restauración verificados (huellas idénticas)"
