# ADR 0011 — Inferir el idioma que pide una oferta cuando la fuente no lo publica

- **Estado:** aceptada
- **Fecha:** 2026-12-05

## Contexto

El filtro de idioma de la bandeja y el componente «idioma» del puntaje dependen de `Oferta.idioma`, pero casi
ninguna fuente lo publica: Get on Board lo deja vacío en ~6 de cada 10 ofertas, y Himalayas, Remotive y los ATS
(Greenhouse, Lever, Ashby) no lo traen nunca. El 2026-12-05 había 853 ofertas vigentes sin idioma de 949: el
filtro casi no filtraba, y una oferta en portugués recibía el puntaje de idioma completo («no especificado»).

Al medir contra las 96 ofertas de Get on Board que sí lo publican apareció un matiz: su `lang` es el idioma que
la oferta **pide**, no el idioma en que está escrita. Una oferta en español que exige «inglés B2/C1 excluyente»
viene con `lang: en`.

## Decisión

- **Inferir del texto, sin dependencias**: `domain/idioma.py` (puro y determinista) cuenta palabras funcionales
  propias de cada idioma (las compartidas entre español y portugués no cuentan) y solo responde con un mínimo de
  evidencia y una ventaja clara; si no, `None` («no indica»). Después revisa si el texto **exige** el otro idioma
  (inglés con «avanzado», «B2», «excluyente», «bilingüe»…; español «fluent», «native», «in Spanish»), salvo que la
  mención sea «deseable», de lectura técnica o negada («no excluyente», «not required»). Un requisito escrito en
  inglés dentro de un texto en español («Fluent English») también cuenta (revisión Sourcery, PR #28).
- **Marcar lo inferido**: `Oferta.idioma_inferido` (columna nueva, migración 0010). La API lo expone, la UI muestra
  «Inglés (inferido)» y el detalle del puntaje dice «en (inferido)». Puntúa y filtra igual que un idioma publicado.
  El filtro «no indica» deja solo las que no tienen idioma ni publicado ni inferido: es «no sabemos», no «la fuente
  no lo dijo».
- **Lo publicado manda**: solo se infiere cuando la fuente no trae idioma.
- **Lo ya guardado** se rellena en la migración 0010 con la misma función; el arranque re-puntúa después.

## Alternativas descartadas

- **Una librería de detección** (`langdetect`, `lingua`, fastText): detectan el idioma del texto, no el que la oferta
  pide, que es lo que importa; además suman una dependencia pesada o no determinista para tres idiomas.
- **Un LLM**: costo por oferta y resultado no reproducible, para una decisión que unas reglas resuelven.
- **Dejarlo en «no indica»**: el filtro seguiría sin servir para 9 de cada 10 ofertas.

## Consecuencias

- Medido con datos reales: 90 de 96 coincidencias con Get on Board. En los 6 desacuerdos la etiqueta de la fuente
  contradice el propio texto (piden «inglés fluido» y vienen marcadas `es`, o no mencionan el inglés y vienen `en`).
  Las 853 vigentes sin idioma (143 de Get on Board y 710 de las demás fuentes) quedaron todas con idioma inferido.
- Puede equivocarse: por eso queda marcado y visible, y ante la duda no responde.
- Si cambia `inferir_idioma`, hace falta una migración nueva que recalcule; la 0010 no se reescribe.
