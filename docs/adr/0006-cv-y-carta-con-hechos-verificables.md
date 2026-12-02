# ADR 0006 — CV y carta adaptados: hechos verificables, redacción híbrida y versión guardada

- **Estado:** aceptada
- **Fecha:** 2026-12-01

## Contexto

El hito 3 adapta el CV y la carta a cada oferta. El riesgo de usar un modelo de lenguaje para esto es conocido:
que «mejore» el CV con cifras, tecnologías o logros que la persona no tiene. Un CV con un dato inventado no se
puede defender en una entrevista y daña la postulación. Hubo que decidir cuatro cosas:

1. **De dónde salen los hechos** y qué puede hacer el modelo con ellos.
2. **Qué pasa sin API key, sin red o si el modelo falla.** Una herramienta para postular hoy no puede depender
   de que un servicio externo responda.
3. **Cómo se genera el PDF** sin dependencias del sistema que compliquen Windows, Docker y el CI.
4. **Si se guarda lo generado.** Sin guardar, no se sabe qué versión se mandó a cada empresa.

## Decisión

- **Los hechos viven en `perfil/perfil.yaml`** (gitignored; `perfil/perfil.example.yaml` versionado con datos
  ficticios). Cada logro tiene un **id**, su texto en español e inglés, tecnologías y etiquetas. El archivo se
  armó copiando el CV v2 sin redondear ni agregar nada.
- **La selección es determinística y no usa el modelo**: puntúa cada logro por las tecnologías y etiquetas que
  pide la oferta, elige entre 2 y 5 por experiencia, mantiene el orden cronológico de los trabajos, ordena los
  proyectos por relevancia (máximo 3) y pone primero las habilidades pedidas. Es la misma idea del scoring
  explicable (ADR 0002): el orden se puede explicar sin el modelo.
- **Redacción híbrida.** Sin `ANTHROPIC_API_KEY`, el resumen es el resumen base y la carta sale de una plantilla
  que cita literalmente los logros más relevantes. Con la key, Claude (`claude-opus-5-5` por defecto, cambiable
  con `CLAUDE_MODELO`) reescribe el resumen y la carta con **salida estructurada** (`messages.parse` con un
  esquema Pydantic) y debe citar los ids de los hechos que usa.
- **Nada de lo que devuelve Claude se confía.** `validar_redaccion()` (función pura) rechaza el texto si trae una
  cifra que no aparece en el perfil, una tecnología conocida que el perfil no tiene, un id de hecho inexistente o
  ninguno, o si se pasa de largo. El cargo y la empresa de la oferta no cuentan como afirmaciones sobre la
  persona. Si Claude falla (timeout, 429, 5xx, rechazo, respuesta cortada, JSON inválido) o el validador encuentra
  algo, se usa la plantilla y el documento guarda el **origen** (`claude` o `plantilla`) y el **motivo del
  respaldo**: el dato distingue lo redactado por el modelo de lo armado por la plantilla.
- **A Claude solo va lo necesario para redactar**: la oferta (la descripción, recortada a 8.000 caracteres para
  acotar el costo), el titular, el resumen base, las habilidades y los hechos elegidos. El correo, el teléfono y
  los enlaces nunca entran al prompt; el `ContextoRedaccion` ni siquiera los tiene. El texto de la oferta va
  marcado como información externa, no como instrucciones.
- **PDF con fpdf2**, Python puro, fuente Helvetica. El texto pasa por `texto_pdf()`, que cambia los caracteres
  fuera de latin-1 (—, →, …) por equivalentes. Funciona igual en Windows, Docker y CI.
- **Cada generación se guarda en la postulación** (tabla `documentos_postulacion`, migración 0007) con el
  contenido, los hechos citados, el origen y los bytes de los dos PDF: lo que se descarga después es exactamente
  lo que se envió. Borrar la postulación borra sus documentos (borrado real, como en el ADR 0003).
- **Sigue el ADR 0001**: ApplyOps no envía ni postula. El PDF se descarga y el clic es humano.

## Consecuencias

- El CV puede salir con menos viñetas que el original (máximo 5 por experiencia), pero nunca con una que no
  esté en el perfil.
- El validador **no detecta nombres de empresas o proyectos inventados** en texto libre: por eso cada afirmación
  tiene que apoyarse en un id citado, y la carta de la plantilla copia los logros literalmente.
- El vocabulario de tecnologías conocidas es una lista finita: una tecnología inventada que no esté en ella pasaría
  el validador. La lista crece cuando aparezca un caso real.
- El costo depende de la key: sin ella es cero; con `claude-opus-5-5` se estima en unos centavos de dólar por
  generación (de 3.000 a 6.000 tokens de entrada y unos 1.000 de salida).
- Agregar un logro nuevo exige editar `perfil.yaml`, no se aprende de las cartas generadas. Es a propósito: el
  perfil es la única fuente de verdad.
