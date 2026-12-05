#!/bin/sh
# Restaura un respaldo de respaldar.sh como la base indicada por PGDATABASE (variables de libpq).
#
#   CONFIRMAR=si restaurar.sh /respaldos/applyops-20261205T030000Z-a1b2c3.dump
#
# Cómo (revisión Sourcery, PR #29): restaura en una base NUEVA y vacía (`<base>_restaurando`) y, solo
# si todo salió bien, intercambia los nombres en una transacción: la actual pasa a
# `<base>_antes_<fecha UTC>` y la restaurada toma su nombre. Así:
#   - la base queda EXACTAMENTE como el respaldo (un `pg_restore --clean` sobre la base existente
#     dejaba las tablas creadas después del respaldo);
#   - si el restore falla, la base actual no se tocó;
#   - si se eligió el respaldo equivocado, la anterior sigue ahí (borrarla a mano tras verificar).
#
# Exige el `.sha256` correcto (sin él no restaura) y CONFIRMAR=si. Detén la API antes (docker compose
# stop api ui): renombrar una base exige que nadie esté conectado a ella. El usuario necesita
# CREATEDB (el de Compose es superusuario). Códigos: 2 uso, 3 integridad, 4 sin confirmar,
# 5 falló el restore, 6 no se pudo intercambiar (la base actual queda intacta).
#
# Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
set -eu

archivo="${1:?uso: CONFIRMAR=si restaurar.sh <respaldo.dump>}"
: "${PGDATABASE:?definir PGDATABASE}"
[ -f "$archivo" ] || { echo "No existe $archivo" >&2; exit 2; }

[ -f "$archivo.sha256" ] \
  || { echo "Falta $archivo.sha256: sin checksum no se restaura" >&2; exit 3; }
(cd "$(dirname "$archivo")" && sha256sum -c "$(basename "$archivo").sha256") \
  || { echo "El checksum no coincide: $archivo está corrupto o incompleto" >&2; exit 3; }

if [ "${CONFIRMAR:-}" != "si" ]; then
  echo "Esto REEMPLAZA la base «$PGDATABASE» en ${PGHOST:-localhost}. Repite con CONFIRMAR=si." >&2
  exit 4
fi

base="$PGDATABASE"
nueva="${base}_restaurando"
anterior="${base}_antes_$(date -u +%Y%m%dT%H%M%SZ)"
# Comandos de administración contra la base de mantenimiento: no se puede renombrar la base a la que
# uno está conectado.
admin() { PGDATABASE=postgres psql -v ON_ERROR_STOP=1 -qAt "$@"; }

echo "Restaurando $archivo en una base nueva («$nueva»)"
dropdb --maintenance-db=postgres --if-exists "$nueva"
createdb --maintenance-db=postgres --template=template0 "$nueva"
if ! pg_restore --no-owner --no-privileges --single-transaction --exit-on-error \
  --dbname="$nueva" "$archivo"; then
  dropdb --maintenance-db=postgres --if-exists "$nueva"
  echo "El restore falló: «$base» no se tocó" >&2
  exit 5
fi

existe=$(admin -v base="$base" <<'SQL'
SELECT count(*) FROM pg_database WHERE datname = :'base';
SQL
)
# ALTER DATABASE ... RENAME es transaccional: o se hacen los dos renombres o ninguno.
if ! admin -v base="$base" -v nueva="$nueva" -v anterior="$anterior" -v existe="$existe" <<'SQL'
BEGIN;
\if :existe
ALTER DATABASE :"base" RENAME TO :"anterior";
\endif
ALTER DATABASE :"nueva" RENAME TO :"base";
COMMIT;
SQL
then
  echo "No se pudo intercambiar: ¿hay conexiones a «$base»? Detén api y ui y repite." >&2
  echo "«$base» quedó intacta; la restaurada sigue como «$nueva»." >&2
  exit 6
fi

echo "Restauración terminada: «$base» es ahora el respaldo."
if [ "$existe" = 1 ]; then
  echo "La base anterior quedó como «$anterior». Bórrala cuando verifiques la restaurada:"
  echo "  dropdb --maintenance-db=postgres \"$anterior\""
fi
