# ADR 0005 — Contratos de mantención y MRR: precio pactado, historial con fecha efectiva y horas reales

- **Estado:** aceptada
- **Fecha:** 2026-12-01

## Contexto

El módulo Servicios ya lleva el embudo (0.5.0) y cotiza (0.6.0). El plan de negocio mide el éxito con el
**MRR** (ingreso mensual recurrente de las mantenciones): USD 650 al 15-mar-2027 y USD 1.500 o más con 3 o más
clientes en mantención para decidir si el negocio escala. También fija un **tope de capacidad**: como máximo
4 mantenciones, de las cuales 2 Pro, porque hay unas 12 h por semana disponibles.

Para medir eso hacen falta contratos. Hubo que decidir cuatro cosas:

1. **Qué precio vale.** El cotizador recalcula con el catálogo vigente: una cotización todavía no está firmada.
   Un contrato, en cambio, ya es un compromiso.
2. **Cómo se mueve un contrato** (pausas, bajas, cambios de plan) sin que el MRR de meses pasados cambie al
   editarlo.
3. **Si se miden las horas reales.** Un plan Estándar de USD 300 con 4 h incluidas se vuelve un mal negocio si en
   la práctica consume 10 h.
4. **Qué pasa con el borrado real** que exige el ADR 0003 cuando el prospecto ya tiene contratos.

## Decisión

- **El contrato copia el plan al firmarse**: guarda la clave, el nombre, el precio mensual y las horas del plan.
  Subir los precios del catálogo no mueve los contratos vigentes ni el MRR. Solo nace desde una oportunidad en
  **ganado**, y una oportunidad tiene como mucho un contrato no terminado.
- **Estados `activo`, `pausado` y `terminado`**, con un historial de eventos (`alta`, `pausa`, `reanudacion`,
  `termino`, `cambio_plan`) que lleva **fecha efectiva**, el estado resultante y el precio vigente desde ese día.
  Las fechas no pueden ir hacia atrás: así el historial siempre se puede reproducir.
- **El MRR se calcula a partir del historial, no del estado actual**: `mrr_en(contratos, dia)` reproduce cada
  contrato hasta ese día. Un contrato pausado sale del MRR pero el cliente sigue contando para la capacidad. Para
  terminar un contrato hay que dar un motivo, y el término cuenta como baja.
- **Horas por mes**: se registran las horas trabajadas en cada contrato. Si en un mes superan las del plan, aparece
  el aviso «horas excedidas». La tarifa efectiva del mes (precio / horas) avisa cuando cae bajo la tarifa mínima del
  catálogo. Es la misma regla del cotizador (ADR 0002 en espíritu: el número explica por qué).
- **La capacidad avisa, no bloquea**: el quinto contrato o el tercer Pro generan un aviso en el panel. La decisión
  de aceptar más carga es de la persona.
- **Métricas semanales por eventos**, en semanas de lunes a lunes en `America/Santiago`. Es la misma función de
  semana que usan las postulaciones, extraída a un módulo compartido. Mide los contactos contra la meta de 25 por
  semana del ADR 0003, más reuniones, propuestas, ganadas, desarrollo facturado, altas, bajas y MRR.
- **Borrar un prospecto borra sus contratos.** El borrado real del ADR 0003 abarca todo lo que cuelga del
  prospecto. Lo hace el caso de uso del embudo, no una FK, por la misma razón que con las oportunidades: en SQLite
  las FK vienen apagadas.

## Consecuencias

- El MRR histórico es estable y se puede auditar: editar el catálogo o el contrato de hoy no reescribe el pasado.
- Corregir un evento mal registrado exige un evento nuevo, no editar uno viejo. Es la misma disciplina que la de
  un libro contable.
- Las horas dependen de que la persona las anote. Si no se anotan, la tarifa efectiva aparece como «sin datos», no
  como infinita.
- Facturación y cobranza (boletas, pagos atrasados) quedan fuera de este hito. Si se agregan, el contrato es el
  lugar desde donde colgarlas.
