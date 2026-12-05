#!/bin/sh
# Restaura un respaldo de respaldar.sh sobre la base indicada por PGDATABASE (variables de libpq).
#
#   CONFIRMAR=si restaurar.sh /respaldos/applyops-20261205T030000Z.dump
#
# REEMPLAZA el contenido de la base (`--clean --if-exists`): por eso exige CONFIRMAR=si. Antes
# comprueba el checksum `.sha256` (un archivo corrupto o truncado no se restaura) y corre en UNA
# transacción: si algo falla a la mitad, la base queda como estaba. Detén la API antes de restaurar
# producción (docker compose stop api ui): si no, puede escribir entre el borrado y la carga.
#
# Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
set -eu

archivo="${1:?uso: CONFIRMAR=si restaurar.sh <respaldo.dump>}"
: "${PGDATABASE:?definir PGDATABASE}"
[ -f "$archivo" ] || { echo "No existe $archivo" >&2; exit 2; }

if [ -f "$archivo.sha256" ]; then
  (cd "$(dirname "$archivo")" && sha256sum -c "$(basename "$archivo").sha256") \
    || { echo "El checksum no coincide: $archivo está corrupto o incompleto" >&2; exit 3; }
else
  echo "Aviso: $archivo no tiene .sha256; se restaura sin comprobar integridad" >&2
fi

if [ "${CONFIRMAR:-}" != "si" ]; then
  echo "Esto REEMPLAZA la base «$PGDATABASE» en ${PGHOST:-localhost}. Repite con CONFIRMAR=si." >&2
  exit 4
fi

echo "Restaurando $archivo en «$PGDATABASE»"
pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction --exit-on-error \
  --dbname="$PGDATABASE" "$archivo"
echo "Restauración terminada"
