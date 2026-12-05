#!/bin/sh
# Respaldo de la base de ApplyOps: pg_dump en formato custom, verificado, con checksum y rotación.
#
# Corre donde haya pg_dump 16 (la imagen postgres:16-alpine): en Compose, con el servicio `respaldo`
#   docker compose --profile respaldo run --rm respaldo
# La conexión sale de las variables estándar de libpq: PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE.
#
#   RESPALDOS_DIR        carpeta de destino (obligatoria; fuera del volumen de la base)
#   RESPALDOS_CONSERVAR  cuántos respaldos dejar (defecto 14: dos semanas con uno diario)
#   RESPALDOS_METRICAS   opcional: archivo .prom para el textfile collector de node_exporter, con la hora
#                        del último respaldo correcto (la alerta ApplyOpsRespaldoViejo lo lee)
#
# Garantías: un respaldo a medias nunca queda con el nombre final (se escribe a `.parcial` y se
# renombra), solo se renombra si `pg_restore --list` lo puede leer, y la rotación corre DESPUÉS de
# tener el nuevo: un fallo nunca deja menos respaldos que antes. Sale con código ≠ 0 ante cualquier
# error, para que cron o el orquestador lo vean.
#
# Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
set -eu

: "${RESPALDOS_DIR:?definir RESPALDOS_DIR (carpeta de destino)}"
: "${PGDATABASE:?definir PGDATABASE}"
CONSERVAR="${RESPALDOS_CONSERVAR:-14}"
case "$CONSERVAR" in
  '' | *[!0-9]* | 0) echo "RESPALDOS_CONSERVAR debe ser un entero ≥ 1 (vino «$CONSERVAR»)" >&2; exit 2 ;;
esac

mkdir -p "$RESPALDOS_DIR"
nombre="applyops-$(date -u +%Y%m%dT%H%M%SZ).dump"
destino="$RESPALDOS_DIR/$nombre"
parcial="$destino.parcial"
trap 'rm -f "$parcial"' EXIT

echo "Respaldando «$PGDATABASE» en $destino"
pg_dump --format=custom --no-owner --no-privileges --file="$parcial"
# Un dump que pg_restore no puede listar no es un respaldo: se descarta antes de renombrarlo.
pg_restore --list "$parcial" > /dev/null
mv "$parcial" "$destino"
(cd "$RESPALDOS_DIR" && sha256sum "$nombre" > "$nombre.sha256")
bytes=$(wc -c < "$destino" | tr -d ' ')
echo "Respaldo listo: $bytes bytes"

# Rotación: los nombres llevan la fecha UTC y el glob sale ordenado, así que los primeros son los más
# viejos. Hay al menos uno (el recién creado), así que el glob nunca queda sin expandir.
set -- "$RESPALDOS_DIR"/applyops-*.dump
sobran=$(($# - CONSERVAR))
for viejo in "$@"; do
  [ "$sobran" -gt 0 ] || break
  echo "Rotación: borro $(basename "$viejo")"
  rm -f "$viejo" "$viejo.sha256"
  sobran=$((sobran - 1))
done

if [ -n "${RESPALDOS_METRICAS:-}" ]; then
  # Escritura atómica: node_exporter nunca lee un archivo a medio escribir.
  {
    echo "# HELP applyops_respaldo_ultimo_ok_timestamp_seconds Momento (epoch) del último respaldo correcto"
    echo "# TYPE applyops_respaldo_ultimo_ok_timestamp_seconds gauge"
    echo "applyops_respaldo_ultimo_ok_timestamp_seconds $(date -u +%s)"
    echo "# HELP applyops_respaldo_ultimo_bytes Tamaño del último respaldo correcto"
    echo "# TYPE applyops_respaldo_ultimo_bytes gauge"
    echo "applyops_respaldo_ultimo_bytes $bytes"
  } > "$RESPALDOS_METRICAS.tmp"
  mv "$RESPALDOS_METRICAS.tmp" "$RESPALDOS_METRICAS"
fi
