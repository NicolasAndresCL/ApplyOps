# Runbook — respaldos de la base

**SLO:** siempre existe un respaldo correcto de menos de 26 h, y restaurarlo deja la base idéntica (lo comprueba
`scripts/probar_respaldo.sh` en cada CI).

Los respaldos traen **datos personales** (postulaciones, prospectos, CV generados): la carpeta `respaldos/` está en
`.gitignore` y `.dockerignore`, y nunca se sube a ningún lado sin cifrar.

## Cómo funciona

`deploy/respaldos/respaldar.sh` corre `pg_dump` en formato custom en la imagen `postgres:16-alpine`, la misma de la
base. Escribe primero a `.parcial` y solo renombra si `pg_restore --list` puede leer el archivo, deja un `.sha256`
al lado y borra los más viejos que `RESPALDOS_CONSERVAR` (14 por defecto). Los archivos salen con permisos `600` y
nombre `applyops-<fecha UTC>-<aleatorio>.dump` (dos corridas a la vez no se pisan). En Compose deja además
`applyops.prom` con la hora del último respaldo correcto en una carpeta aparte (`respaldos-metricas/`, o la de
`RESPALDOS_METRICAS_DIR_HOST`), para que node_exporter la lea sin tocar los datos. Esa hora es lo que miran las
alertas.

El contenedor corre como root (la imagen no define otro usuario para comandos sueltos): crea la carpeta si no
existe y los archivos quedan de root con `600`. Lo que los copie fuera del servidor (p. ej. `rclone`) debe correr
como root o con `sudo`.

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
15 3 * * * cd /opt/applyops && RESPALDOS_METRICAS_DIR_HOST=/var/lib/node_exporter/textfile docker compose --profile respaldo run --rm respaldo >> /var/log/applyops-respaldo.log 2>&1
```

- `15 3 * * *`: minuto 15, hora 3, todos los días.
- `cd /opt/applyops`: Compose busca `docker-compose.yml` y `.env` en la carpeta actual. Usa la ruta real del
  despliegue.
- `RESPALDOS_METRICAS_DIR_HOST=…`: la carpeta del host que lee el textfile collector de node_exporter
  (`--collector.textfile.directory`). Compose la monta en `/metricas` y el script escribe ahí `applyops.prom`
  (permisos `644`: no trae datos personales). También puede ir en `.env`.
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
   docker compose --profile respaldo run --rm -e CONFIRMAR=si --entrypoint sh respaldo /scripts/restaurar.sh /respaldos/applyops-20261205T031500Z-a1b2c3.dump
   ```

   - `--entrypoint sh`: reemplaza `respaldar.sh` por un shell que corre `restaurar.sh`.
   - `-e CONFIRMAR=si`: sin esto el script se niega a tocar la base, porque REEMPLAZA su contenido.
   - Antes comprueba el `.sha256`: si falta o no coincide, no restaura (`Falta …sha256` / `El checksum no coincide`).
   - Restaura en una base nueva (`applyops_restaurando`) y solo si todo salió bien intercambia los nombres: la
     base queda exactamente como el respaldo (sin tablas creadas después) y la actual pasa a
     `applyops_antes_<fecha>`. Si el restore falla, la actual no se tocó.
   - Se espera `applyops-….dump: OK`, `Restauración terminada` y el nombre de la base anterior.
   - `No se pudo intercambiar: ¿hay conexiones…?` (código 6): algo sigue conectado a `applyops`. Detén `api` y `ui`
     y repite; la base actual quedó intacta.

3. **Levantar la app** y comprobar:

   ```bash
   docker compose up -d --wait api ui
   ```

   `--wait` espera a que los healthchecks pasen. Al arrancar, la API aplica las migraciones pendientes (un respaldo
   anterior puede venir con un esquema más viejo) y re-puntúa con los perfiles actuales.

4. **Borrar la base anterior** cuando la app funcione con la restaurada (hasta entonces es tu forma de deshacer):

   ```bash
   docker compose exec db dropdb -U applyops applyops_antes_20261205T031500Z
   ```

   `exec db` corre el comando dentro del contenedor de la base. Usa el nombre exacto que imprimió la restauración.
   Si en cambio quieres volver atrás: detén `api ui`, renombra con `ALTER DATABASE` (la restaurada a otro nombre y
   la `_antes_` a `applyops`) desde `psql -d postgres`, y levanta la app.

## Simulacro mensual

`scripts/probar_respaldo.sh` comprueba la mecánica en cada CI con datos de prueba. Una vez al mes, restaura un
respaldo REAL en un PostgreSQL desechable, sin tocar producción:

```bash
docker run -d --name simulacro --network none -e POSTGRES_PASSWORD=simulacro -e POSTGRES_USER=applyops -e POSTGRES_DB=applyops -v "$PWD/respaldos:/respaldos:ro" -v "$PWD/deploy/respaldos:/scripts:ro" postgres:16-alpine
```

- `-d --name simulacro`: en segundo plano, con un nombre para borrarlo después.
- `--network none`: sin red. La base trae datos REALES: ningún otro contenedor del servidor puede conectarse a
  ella; `docker exec` sigue funcionando porque entra por dentro.
- `-v …:ro`: los respaldos y los scripts, en solo lectura.

Espera unos segundos y restaura el último respaldo:

```bash
docker exec -e PGUSER=applyops -e PGDATABASE=applyops -e PGHOST=localhost -e CONFIRMAR=si simulacro sh -c 'sh /scripts/restaurar.sh "$(ls /respaldos/applyops-*.dump | sort | tail -n 1)"'
```

- `$(ls … | sort | tail -n 1)`: el respaldo más nuevo (los nombres llevan la fecha UTC).
- `PGHOST=localhost` sin clave funciona porque la imagen oficial confía en las conexiones locales del propio
  contenedor (lo mismo usa `scripts/probar_respaldo.sh`).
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

Restaurar necesita espacio para DOS bases mientras exista la `_antes_`. Si el disco se llena, la rotación no corre
(el respaldo nuevo falla antes). Libera espacio o baja
`RESPALDOS_CONSERVAR`: los respaldos viejos se pueden borrar a mano, siempre que quede al menos uno.
