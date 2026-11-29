# ADR 0003 — Embudo comercial de servicios sin contacto automatizado

- **Estado:** aceptada
- **Fecha:** 2026-11-29

## Contexto

ApplyOps nació para buscar empleo. Desde la 0.5.0 también sirve para **vender servicios**: apps llave en
mano (backend, frontend y base de datos) desplegadas en un VPS, con un plan de mantención mensual. Para eso
suma un módulo «Servicios» con prospectos, oportunidades por etapa, cotizaciones y contratos.

Llevar el embudo a una herramienta abre la misma tentación que el ADR 0001 cerró para las postulaciones:
mandar mensajes en masa por LinkedIn, enviar propuestas automáticas en Workana o raspar directorios de
empresas. Los problemas son los mismos, y algunos peores:

1. **Términos de uso.** LinkedIn, Workana y Upwork prohíben la automatización de mensajes y propuestas,
   y suspenden cuentas por ello.
2. **Ley 21.719** (datos personales, vigente desde el 2026-12-01). Un prospecto es una persona con nombre,
   cargo y contacto. Recolectarlos raspando y escribirles en masa no tiene base de licitud defendible.
3. **Rendimiento.** Un mensaje personalizado a un dueño de pyme convierte; un mensaje genérico no.

## Decisión

- **Nada envía mensajes, correos, propuestas ni postulaciones por su cuenta.** ApplyOps prepara (borrador
  de propuesta en Markdown, cotización, recordatorio de seguimiento) y la persona decide y envía.
- **Las oportunidades se leen solo de APIs o feeds públicos** cuyo acceso automatizado esté permitido
  (Get on Board, API pública de Mercado Público con su ticket). Las de portales sin API (LinkedIn,
  Workana, Contra, Upwork) se cargan a mano, igual que las ofertas del ADR 0001.
- **Pasar una oportunidad al embudo es un clic humano.** La recolección puntúa, pero no crea prospectos.
- **Datos mínimos del prospecto:** empresa, nombre y cargo del contacto, canal y un medio de contacto
  comercial. Nada de datos sensibles. Un prospecto perdido puede borrarse.
- El puntaje de oportunidades es **determinista y explicable**, como el de ofertas (ADR 0002).
- **El módulo no se expone fuera de localhost** hasta que exista autenticación (hito 6), porque guarda
  datos personales de terceros.

## Consecuencias

- El volumen de contactos lo pone la persona (meta de 25 por semana), no la herramienta. La métrica
  semanal mide esa disciplina en vez de reemplazarla.
- Cada fuente nueva de oportunidades debe justificar en su PR que su acceso automatizado está permitido,
  con la misma checklist del ADR 0001.
- El borrado de prospectos tiene que ser real (no solo un estado), para poder responder a una solicitud
  de supresión.
