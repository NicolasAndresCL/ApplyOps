# perfil/

Datos del candidato que alimentan el scoring y la generación del CV y la carta adaptados.

| Archivo | Versionado | Para qué |
|---|---|---|
| `busqueda.example.yaml` | Sí | Plantilla de criterios de búsqueda: skills, sueldo, modalidad, seniority, idiomas. |
| `busqueda.yaml` | **No** (`.gitignore`) | Tus criterios reales. Si no existe, la app usa el ejemplo y lo avisa en el log. |
| `perfil.example.yaml` | Sí | Plantilla del perfil del CV con datos FICTICIOS: muestra el formato bilingüe. |
| `perfil.yaml` | **No** (`.gitignore`) | Tus hechos reales del CV (hito 3, 0.9.0). Lleva datos de contacto: nunca se versiona. |
| `catalogo_servicios.example.yaml` | Sí | Catálogo de precios del módulo Servicios (el real tampoco se versiona). |

## Perfil del CV (`perfil.yaml`)

Es la **única fuente de hechos** del CV y la carta: cada viñeta es un *logro* con un `id` estable,
su texto en español e inglés, sus `tecnologias` y sus `etiquetas`. Para una oferta, ApplyOps elige
y ordena los logros que más calzan (entre 2 y 5 por experiencia, máximo 3 proyectos, las habilidades
que pide la oferta primero) y **nunca reordena tus trabajos**. Si hay `ANTHROPIC_API_KEY`, Claude
reescribe el resumen y la carta, pero solo puede usar estos hechos: un validador rechaza el texto que
traiga cifras o tecnologías que no estén acá o que cite ids inexistentes, y entonces se usa la plantilla.

Para empezar:

1. Copia `perfil.example.yaml` a `perfil.yaml`.
2. Reemplaza los datos ficticios por los tuyos, en ambos idiomas. Sin `en`, el CV en inglés usa el español.
3. Mantén cada `id` único en todo el archivo; si repites uno o falta un campo, la API responde 422 con
   la ruta del campo malo (`experiencias.0.logros.1.texto.es: Field required`).

El archivo se relee cuando cambia (no hace falta reiniciar la API). La app **arranca sin él**: el error
`perfil_cv_no_configurado` (HTTP 409) aparece solo al generar un CV.

En Docker Compose esta carpeta se monta de solo lectura en `/app/perfil`.
