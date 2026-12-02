# ADR 0008 — Más fuentes de ofertas, condiciones de cada API y deduplicación por agrupación

- **Estado:** aceptada
- **Fecha:** 2026-12-02

## Contexto

Hasta la 0.10.0 las ofertas de empleo venían solo de Get on Board. El hito 5 suma fuentes con API pública para
ampliar el alcance sin romper el ADR 0001 (nada de scraping ni de iniciar sesión). Hubo que decidir:

1. **Qué fuentes** y cómo cumplir las condiciones de uso de cada una.
2. **Cómo encajan** fuentes que no buscan por palabra clave (feeds y job boards de empresas) en un puerto pensado
   para buscar por consulta.
3. **Qué hacer con la misma vacante publicada en dos lugares.**
4. **Qué pasa cuando una fuente falla una y otra vez.**

## Decisión

- **Fuentes nuevas**, leídas sus condiciones en vivo el 2026-12-02:
  - **Remotive** (`category=software-dev`): su aviso legal pide enlazar a la URL de Remotive, nombrarla como fuente
    y consultar como máximo 4 veces al día. Se descarga una vez y se guarda en caché 6 horas (mínimo forzado en la
    configuración); la oferta enlaza a Remotive y la UI dice «Vía Remotive».
  - **Himalayas** (búsqueda por palabra clave, con tope de páginas): sus términos permiten el uso personal dentro de
    los límites, piden atribución, no republicar en masa y **retirar las ofertas vencidas**. La UI dice «Vía
    Himalayas» y la oferta guarda su `expiryDate` como `vence_en`: vencida, sale de la bandeja aunque la fuente no
    haya respondido completa.
  - **Greenhouse, Lever y Ashby**, solo para las **empresas objetivo** de `perfil/empresas_objetivo.yaml`
    (gitignored; `.example` versionado). Son las APIs públicas que esas empresas exponen para su página de empleo.
  - **RemoteOK queda fuera**: exige atribución visible con enlace y trae mucho ruido.
- **El puerto `FuenteOfertas` no cambia.** Las fuentes que no buscan por consulta (Remotive y los ATS) descargan una
  vez por ciclo con caché en memoria y filtran cada consulta en el cliente.
- **Deduplicación por agrupación, sin borrar.** Cada copia se guarda; la columna `grupo` (empresa sin forma
  jurídica + título normalizado, sin quitar el seniority) las une. La bandeja muestra la de mayor puntaje (empate:
  la que publica sueldo, luego la más reciente) y avisa «También en: …». Se agrupa antes de aplicar el límite.
  Las postulaciones siguen apuntando a una oferta concreta.
- **Circuit breaker por fuente**: tras 3 ciclos seguidos con todas sus consultas fallidas, la fuente se salta 30
  minutos; un éxito la cierra. Estado en memoria, visible en `GET /fuentes` y en Ajustes.

## Consecuencias

- El grupo es heurístico: dos vacantes distintas con el mismo título en la misma empresa se agrupan (aceptable: se
  ve en «También en») y la misma vacante con títulos distintos no.
- La migración `0009` usa la normalización del dominio para rellenar las filas existentes; si esa normalización
  cambia, hace falta una migración nueva que recalcule la columna.
- Las cachés viven en memoria: reiniciar la API muchas veces seguidas puede gastar el cupo diario de Remotive.
- Himalayas no publica el idioma de la oferta: esas ofertas reciben el componente de idioma completo.
