# Runbook — respaldos de la base

**SLO:** siempre existe un respaldo correcto de menos de 26 h, y restaurarlo deja la base idéntica (lo comprueba
`scripts/probar_respaldo.sh` en cada CI).

Los respaldos traen **datos personales** (postulaciones, prospectos, CV generados): la carpeta `respaldos/` está en
`.gitignore` y `.dockerignore`, y nunca se sube a ningún lado sin cifrar.

## Cómo funciona

`deploy/respaldos/respaldar.sh` corre `pg_dump` en formato custom en la imagen `postgres:16-alpine`, la misma de la
base. Escribe primero a `.parcial` y solo renombra si `pg_restore --list` puede leer el archivo, deja un `.sha256`
al lado y borra los más viejos que `RESPALDOS_CONSERVAR` (14 por defecto). Si se define `RESPALDOS_METRICAS`, deja
la hora del último respaldo correcto para node_exporter. Esa hora es lo que miran las alertas.

## Respaldar ahora

```bash
docker compose --profile respaldo run --rm respaldo
```

- `--profile respaldo`: activa el servicio `respaldo`, que `docker compose up` no levanta.
- `run --rm respaldo`: lo corre una vez y borra el contenedor al terminar.
- Se espera `Respaldo listo: N bytes` y, desde el respaldo número 15, líneas `Rotación: borro …`.
- Si falla, el código de salida es distinto de 0 y no queda ningún archivo a medias. Revisa el mensaje: casi
  siempre es que `db` no está arriba o que falta `POSTGRES_PASSWORD` en `.env`.

## Programarlo en el VPS (diario)

```bash
crontab -e
```

Abre la tabla de tareas programadas del usuario en el editor. Agrega esta línea (un respaldo diario a las
03:15, hora del servidor):

```cron
15 3 * * * cd /opt/applyops && RESPALDOS_METRICAS=/var/lib/node_exporter/textfile/applyops.prom docker compose --profile respaldo run --rm respaldo >> /var/log/applyops-respaldo.log 2>&1
```

- `15 3 * * *`: minuto 15, hora 3, todos los días.
- `cd /opt/applyops`: Compose busca `docker-compose.yml` y `.env` en la carpeta actual. Usa la ruta real del
  despliegue.
- `RESPALDOS_METRICAS=…`: la carpeta que lee el textfile collector de node_exporter
  (`--collector.textfile.directory`). Debe estar montada en el contenedor; si no, define `RESPALDOS_DIR_HOST` y
  apunta el collector a esa carpeta.
- `>> … 2>&1`: agrega la salida normal y los errores al log, para revisarlo después.

**Fuera del servidor:** un respaldo en el mismo disco no sobrevive a la pérdida del disco. Copia `respaldos/`
cifrado a otro lugar (por ejemplo, `rclone` con un remoto `crypt`). Queda como pendiente al desplegar.

## Restaurar

1. **Detener la app**, para que no escriba entre el borrado y la carga:

   ```bash
   docker compose stop api ui
   ```

   La base (`db`) sigue arriba; solo se detienen los procesos que escriben en ella.

2. **Restaurar** el respaldo elegido (el más nuevo es el último por nombre):

   ```bash
   docker compose --profile respaldo run --rm -e CONFIRMAR=si --entrypoint sh respaldo /scripts/restaurar.sh /respaldos/applyops-20261205T031500Z.dump
   ```

   - `--entrypoint sh`: reemplaza `respaldar.sh` por un shell que corre `restaurar.sh`.
   - `-e CONFIRMAR=si`: sin esto el script se niega a tocar la base, porque REEMPLAZA su contenido.
   - Antes comprueba el `.sha256`: un archivo corrupto se rechaza con `El checksum no coincide`.
   - Corre en una sola transacción: si algo falla, la base queda como estaba.
   - Se espera `applyops-….dump: OK` y luego `Restauración terminada`.

3. **Levantar la app** y comprobar:

   ```bash
   docker compose up -d --wait api ui
   ```

   `--wait` espera a que los healthchecks pasen. Al arrancar, la API aplica las migraciones pendientes (un respaldo
   anterior puede venir con un esquema más viejo) y re-puntúa con los perfiles actuales.

## Simulacro mensual

`scripts/probar_respaldo.sh` comprueba la mecánica en cada CI con datos de prueba. Una vez al mes, restaura un
respaldo REAL en un PostgreSQL desechable, sin tocar producción:

```bash
docker run -d --name simulacro -e POSTGRES_PASSWORD=simulacro -e POSTGRES_USER=applyops -e POSTGRES_DB=applyops -v "$PWD/respaldos:/respaldos:ro" -v "$PWD/deploy/respaldos:/scripts:ro" postgres:16-alpine
```

- `-d --name simulacro`: en segundo plano, con un nombre para borrarlo después.
- `-v …:ro`: los respaldos y los scripts, en solo lectura.

Espera unos segundos y restaura el último respaldo:

```bash
docker exec -e PGUSER=applyops -e PGDATABASE=applyops -e PGHOST=localhost -e CONFIRMAR=si simulacro sh -c 'sh /scripts/restaurar.sh "$(ls /respaldos/applyops-*.dump | sort | tail -n 1)"'
```

- `$(ls … | sort | tail -n 1)`: el respaldo más nuevo (los nombres llevan la fecha UTC).
- Si dice `applyops-….dump: OK` y luego `Restauración terminada`, el respaldo sirve. Puedes revisar los datos con
  `docker exec simulacro psql -U applyops -c 'select count(*) from ofertas'`.

Bórralo siempre al terminar:

```bash
docker rm -f simulacro
```

## Alertas

| Alerta | Dispara cuando | Qué hacer |
|---|---|---|
| `ApplyOpsRespaldoViejo` | El último respaldo correcto tiene más de 26 h. | Revisar `/var/log/applyops-respaldo.log`: ¿corrió el cron? ¿falló `pg_dump`? Respaldar a mano. |
| `ApplyOpsSinRespaldos` | Nunca hubo métrica de respaldo en 26 h. | O no hay cron, o node_exporter no lee la carpeta de `RESPALDOS_METRICAS`. |

Si el disco se llena, la rotación no corre (el respaldo nuevo falla antes). Libera espacio o baja
`RESPALDOS_CONSERVAR`: los respaldos viejos se pueden borrar a mano, siempre que quede al menos uno.
