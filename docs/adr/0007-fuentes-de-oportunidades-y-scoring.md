# ADR 0007 — Fuentes de oportunidades de Servicios: licitaciones y encargos freelance con puntaje explicable

- **Estado:** aceptada
- **Fecha:** 2026-12-02

## Contexto

El embudo del módulo Servicios (ADR 0003) se llenaba a mano. La 0.10.0 suma fuentes de oportunidades para vender
apps llave en mano y mantención: compras públicas chilenas y encargos freelance. Hubo que decidir:

1. **Qué fuentes**: solo las que tienen API pública y permiten el uso (la regla del ADR 0001 sigue: nada de
   scraping ni de iniciar sesión en portales).
2. **Cómo se guarda una credencial personal** (el ticket de Mercado Público) sin que se filtre.
3. **Cómo se ordenan** cientos de licitaciones de las que solo unas pocas son de software.
4. **Cómo pasa una oportunidad al embudo** sin contactar a nadie.

## Decisión

- **Dos fuentes detrás del puerto `FuenteOportunidades`:**
  - **Mercado Público** (API oficial de ChileCompra, `licitaciones.json`): pide el listado de las activas, descarta
    por nombre las que no calzan con ninguna palabra clave y pide el detalle **de a uno, por código**, con pausa
    (el servidor castiga las peticiones simultáneas con el error `10500`, que se trata como transitorio). Tope de
    detalles por ciclo (`MERCADOPUBLICO_MAX_DETALLES`, 60) muy por debajo del límite de 10.000 peticiones diarias;
    si corta por tope, declara `completa=False` y no se vence nada.
  - **Get on Board, modalidad freelance** (id 3): la API no filtra por modalidad en el servidor, así que se
    recorren las categorías y se filtra en el cliente.
- **El ticket es opcional y secreto.** Sin `MERCADOPUBLICO_TICKET` la fuente queda «no configurada» (ni error ni
  ruido) y la UI explica cómo pedirlo. Con él: `SecretStr`, nunca en `repr`, respuestas, errores ni URL guardadas
  (se guarda la ficha pública), y lo único que se loguea de una URL pasa por `redactar_url()`. Los loggers de
  `httpx`/`httpcore`, que escriben la URL completa, quedan en WARNING. Un test falla si se quita.
- **No se guardan datos personales de funcionarios** (rut, nombre, cargo, código del usuario comprador): solo la
  unidad compradora y su región.
- **Puntaje explicable de 0 a 100**, la misma idea del ADR 0002, con criterios en `perfil/oportunidades.yaml`
  (gitignored; `.example` versionado): palabras clave 50, monto dentro del rango por moneda 25, días hasta el
  cierre 15 y región 10. **Lo desconocido vale la mitad** del componente (monto no publicado, sin fecha de
  cierre, remoto). Una palabra excluida en el título o un tipo de licitación no permitido descarta la oportunidad
  con su motivo, sin borrarla. Los montos no se convierten entre monedas.
- **Recolección aparte de la de ofertas de empleo** (`POST /recolecciones/oportunidades`, con su propio candado) y
  programada opcional (`RECOLECCION_OPORTUNIDADES_INTERVALO_HORAS`, 0 = solo manual).
- **«Llevar al embudo» es un clic humano**: crea el prospecto (con la nota de origen) y la oportunidad en
  `identificado`. No envía nada a nadie (ADR 0003). Llevarla dos veces da 409.

## Consecuencias

- Los contratos de Mercado Público se escribieron desde su diccionario de datos oficial: los fixtures son
  **sintéticos** hasta tener un ticket y capturar respuestas reales. El código de error de ticket inválido es una
  suposición marcada como tal.
- Con los criterios de ejemplo, un encargo de Get on Board sin monto ni cierre que calza en palabras queda en 80:
  el puntaje distingue poco entre encargos freelance (en la primera recolección real, 9 de 32 empataron en 80).
  Afinar las palabras y los pesos con datos reales.
  - **Actualización 2026-12-05:** con criterios reales (25 palabras, saturación 24) los empates en el máximo
    bajaron de 9 a 1, pero quedó otro sesgo: contar el stack mencionado en la descripción premiaba al encargo que
    lista más tecnologías (un .NET + React con Docker y Terraform le ganaba a «AI Automation Engineer»). Ahora una
    palabra del **título** pesa `multiplicador_titulo` veces (×2 por defecto; ×3 en los criterios reales, que con
    los 21 encargos vivos llevó a «AI Automation Engineer» del puesto 11 al 3 y al .NET del 4 al 7). Cada palabra
    cuenta una sola vez y el desglose dice dónde apareció («En el título (×3): … · En la descripción: …»).
  - **Re-puntuar (0.14.0):** el puntaje guardado se calculaba solo al traer la oportunidad; con criterios nuevos o
    una fuente parcial, el ranking mezclaba puntajes de criterios distintos y el «plazo» no avanzaba. Ahora cada
    recolección re-puntúa lo vigente que no trajo y la API re-puntúa todo al arrancar (solo el puntaje, solo lo
    que cambió, bajo el candado de la recolección).
- Compra Ágil no se incluye: su documentación oficial es una imagen sin el contrato del JSON.
- El último resultado de cada fuente (`/oportunidades-externas/fuentes`) vive en memoria: se pierde al reiniciar
  la API, y la próxima recolección lo repone.
