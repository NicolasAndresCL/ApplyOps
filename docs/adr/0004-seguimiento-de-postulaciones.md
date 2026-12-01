# ADR 0004 — Seguimiento de postulaciones: registrar, recordar en la app, no enviar

- **Estado:** aceptada
- **Fecha:** 2026-12-01

## Contexto

Hasta la 0.6.0, ApplyOps encuentra y prioriza ofertas, pero lo que pasa después de postular vive en la
memoria de la persona: a qué empresas postuló, cuáles respondieron, a cuáles conviene escribir de nuevo. La
meta es de **5 a 10 postulaciones dirigidas por semana**, y sin registro no se puede medir si se cumple ni qué
porcentaje recibe respuesta.

El hito 4 agrega ese seguimiento. Hubo que decidir cuatro cosas:

1. **Qué estados** tiene una postulación y cómo se distingue «la empresa dijo que no» de «yo me bajé».
2. **Qué se guarda de la oferta.** Las ofertas recolectadas vencen (ver `marcar_vencidas`) y se re-puntúan; la
   postulación tiene que seguir legible aunque la oferta cambie o desaparezca.
3. **Cómo se avisa** que toca escribir de nuevo. Mandar un correo o un mensaje automático a la empresa queda
   prohibido por el ADR 0001, pero un aviso a la propia persona es otra cosa.
4. **Qué semana** cuenta el resumen. La persona vive en Chile, que tiene horario de verano, y el servidor guarda
   en UTC.

## Decisión

- **Siete estados** con transiciones explícitas en `domain/postulaciones.py` (`TRANSICIONES`):
  `guardada → postulada → entrevista → oferta → aceptada`, más dos salidas: **`rechazada`** (decidió la
  empresa) y **`retirada`** (decidió la persona). Separarlas permite calcular una tasa de respuesta honesta.
  Las varias rondas de entrevista se registran como **notas** del historial, no como estados repetidos.
- **Foto de la oferta al crear la postulación** (título, empresa, URL), **sin clave foránea** hacia `ofertas`.
  `oferta_clave` es **única**: una oferta tiene a lo más una postulación (409 si se repite).
- **El recordatorio vive solo en la app.** Una postulación en `postulada`, `entrevista` u `oferta` «toca
  seguimiento» cuando pasaron **7 días** sin actividad. Anotar algo (por ejemplo «escribí al reclutador»)
  reinicia el plazo. La API lo calcula (`toca_seguimiento`, `proximo_seguimiento`) y la UI lo marca con una
  insignia y un filtro. **Nada se envía**: ni a la empresa (ADR 0001) ni a la persona. El aviso por Telegram
  vía n8n queda para el hito 6, cuando exista despliegue con autenticación.
- **El resumen semanal cuenta eventos del historial** (no estados actuales), en semanas de **lunes 00:00 a
  lunes 00:00 en `America/Santiago`**. Así una postulación del domingo 23:30 en Chile cuenta en esa semana
  aunque en UTC ya sea lunes. `tzdata` va como dependencia explícita porque la imagen slim y Windows pueden no
  traer la base de zonas horarias.
- **La tasa de respuesta es `None` cuando no hay datos**, no 0 %: «aún no postulé a nada» no es lo mismo que
  «nadie me respondió».

## Consecuencias

- La métrica semanal mide la disciplina (cuántas postulé) y el resultado (cuántas respondieron). No reemplaza
  ninguna de las dos.
- Si se borra o vence una oferta, su postulación sigue completa. A cambio, la foto no se actualiza si la
  empresa edita el título de la oferta.
- Avisar fuera de la app exige primero el hito 6 (autenticación y despliegue). Ese cambio necesitará su propio
  ADR si envía algo a un servicio externo.
- La máquina de estados es paralela a la del embudo comercial (`domain/servicios/embudo.py`), pero no la
  comparte: son dominios distintos con reglas distintas (perder una oportunidad exige motivo; retirarse de una
  postulación no). Unificarlas acoplaría dos módulos que evolucionan por separado.
