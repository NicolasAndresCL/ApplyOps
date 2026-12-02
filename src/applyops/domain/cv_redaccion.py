"""Redacción del CV y la carta: plantilla determinística y validador de lo que escribe Claude.

La regla no negociable del hito 3 es que Claude solo REORDENA y REDACTA: los hechos salen
únicamente del perfil. `validar_redaccion()` la hace cumplir con una función pura: rechaza el
texto que traiga una cifra o una tecnología que no esté en el perfil, que cite ids de hechos
que no existen o que pase los largos pactados. Si rechaza, el caso de uso cae a
`redactar_con_plantilla()`, que solo recompone texto literal del perfil y por eso no puede
inventar.

Lo que el validador NO detecta, y por qué se cita por id: nombres de empresas, cargos o títulos
inventados, ni afirmaciones sin cifra («lideré un equipo»). Un texto no se puede comparar
contra el perfil frase por frase sin falsos positivos; por eso `hechos_citados` es obligatorio
(se sabe en qué hechos se apoya), el prompt prohíbe agregar empleadores y la persona revisa el
resultado antes de enviarlo. Las tecnologías se comparan contra un vocabulario conocido
(`TECNOLOGIAS_CONOCIDAS` más las del perfil): una tecnología fuera del vocabulario tampoco se
detecta. El nombre de la empresa y el título de la oferta se ignoran al buscar cifras y
tecnologías (son datos de la oferta, no afirmaciones sobre la persona; «Go Digital» no es Go).

Las cifras se comparan por NÚMERO, no por frase y normalizando separadores: «10.000» y
«10,000» son el mismo número, y el rango «20–25» aporta 20 y 25.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from applyops.domain.cv import (
    Idioma,
    PerfilCv,
    Redaccion,
    Seleccion,
    hechos,
    tecnologias_perfil,
    textos_fuente,
)
from applyops.domain.scoring import menciona, normalizar

# Límites que pide el prompt y exige el validador: un resumen largo deja de serlo y una
# carta de más de una página no se lee.
MAX_PALABRAS_RESUMEN = 90
MAX_PALABRAS_CARTA = 300
MIN_PARRAFOS_CARTA = 2
MAX_PARRAFOS_CARTA = 5
# Tope de palabras de logros que la plantilla copia en la carta: deja aire para el resto.
MAX_PALABRAS_LOGROS_PLANTILLA = 170

# Vocabulario de tecnologías que un texto inventado podría nombrar. No es exhaustivo: cubre lo
# que aparece a diario en ofertas de backend, datos y DevOps. Las del perfil se suman aparte.
TECNOLOGIAS_CONOCIDAS: tuple[str, ...] = (
    "Java", "Kotlin", "Go", "Rust", "C#", "C++", ".NET", "PHP", "Ruby", "Scala", "Swift",
    "TypeScript", "JavaScript", "Perl", "Elixir", "Node.js", "React", "Angular", "Vue",
    "Next.js", "Spring", "Rails", "Laravel", "Express", "Flask", "Django", "FastAPI",
    "AWS", "GCP", "Azure", "Terraform", "Ansible", "Kubernetes", "Docker", "Helm", "Jenkins",
    "GitLab", "Kafka", "Spark", "Airflow", "dbt", "Snowflake", "Redshift", "BigQuery",
    "Databricks", "Hadoop", "MongoDB", "MySQL", "PostgreSQL", "Redis", "Elasticsearch",
    "Cassandra", "DynamoDB", "Oracle", "RabbitMQ", "Celery", "GraphQL", "gRPC", "Prometheus",
    "Grafana", "Datadog", "Splunk", "Tableau", "Power BI", "Selenium", "Playwright", "Pandas",
)  # fmt: skip
# Nombres que también son palabras comunes: solo cuentan con su mayúscula exacta («go to
# production» no es Go; «Express interest» no es Express).
TECNOLOGIAS_AMBIGUAS = frozenset(
    {"Go", "Rust", "Ruby", "Spark", "Swift", "Spring", "Express", "Oracle"}
)

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
_MILES = re.compile(r"\d{1,3}(?:[.,]\d{3})+")


@dataclass(frozen=True, slots=True)
class Hallazgo:
    """Un motivo por el que un texto redactado no se puede usar."""

    tipo: str
    detalle: str


def _palabras(texto: str) -> int:
    return len(texto.split())


def _normalizar_numero(token: str) -> str:
    """«10.000» y «10,000» → «10000»; «0,11» → «0.11»: se compara el número, no su formato."""
    if _MILES.fullmatch(token):
        return re.sub(r"[.,]", "", token)
    return token.replace(",", ".")


def _numeros(texto: str) -> dict[str, str]:
    """Número normalizado → cómo se escribió (para citarlo tal cual en el motivo)."""
    return {_normalizar_numero(t): t for t in _NUMERO.findall(texto)}


def _sin_datos_de_la_oferta(texto: str, *nombres: str) -> str:
    for nombre in nombres:
        if nombre.strip():
            texto = re.sub(re.escape(nombre.strip()), " ", texto, flags=re.IGNORECASE)
    return texto


def _aparece(crudo: str, normalizado: str, tecnologia: str) -> bool:
    """¿El texto nombra la tecnología como palabra completa? Respeta mayúsculas si es ambigua.

    Recibe el texto crudo y su versión normalizada (se normaliza una sola vez por texto).
    """
    if tecnologia in TECNOLOGIAS_AMBIGUAS:
        return re.search(rf"(?<!\w){re.escape(tecnologia)}(?!\w)", crudo) is not None
    return menciona(normalizado, tecnologia)


def _vocabulario(perfil: PerfilCv) -> tuple[str, ...]:
    vistas: dict[str, str] = {}
    for t in (*TECNOLOGIAS_CONOCIDAS, *tecnologias_perfil(perfil)):
        vistas.setdefault(normalizar(t), t)
    return tuple(vistas.values())


def tecnologias_en_texto(perfil: PerfilCv, texto: str) -> tuple[str, ...]:
    """Tecnologías del vocabulario (conocidas + las del perfil) que el texto nombra."""
    normalizado = normalizar(texto)
    return tuple(t for t in _vocabulario(perfil) if _aparece(texto, normalizado, t))


def validar_redaccion(
    redaccion: Redaccion, perfil: PerfilCv, empresa_oferta: str, titulo_oferta: str = ""
) -> tuple[Hallazgo, ...]:
    """Motivos para rechazar el texto de Claude; vacío = se puede usar.

    Revisa: cifras que no están en el perfil, tecnologías del vocabulario que el perfil no
    declara, ids citados que no existen (o ninguno) y los largos. Ver el docstring del módulo
    para lo que NO detecta.
    """
    hallazgos: list[Hallazgo] = []
    resumen = redaccion.resumen.strip()
    parrafos = [p.strip() for p in redaccion.parrafos_carta]

    if not resumen:
        hallazgos.append(Hallazgo("vacio", "El resumen viene vacío"))
    elif _palabras(resumen) > MAX_PALABRAS_RESUMEN:
        hallazgos.append(
            Hallazgo(
                "largo",
                f"El resumen tiene {_palabras(resumen)} palabras (máximo {MAX_PALABRAS_RESUMEN})",
            )
        )
    if not MIN_PARRAFOS_CARTA <= len(parrafos) <= MAX_PARRAFOS_CARTA:
        hallazgos.append(
            Hallazgo(
                "largo",
                f"La carta tiene {len(parrafos)} párrafos (entre {MIN_PARRAFOS_CARTA} y "
                f"{MAX_PARRAFOS_CARTA})",
            )
        )
    if any(not p for p in parrafos):
        hallazgos.append(Hallazgo("vacio", "La carta tiene un párrafo vacío"))
    palabras_carta = sum(_palabras(p) for p in parrafos)
    if palabras_carta > MAX_PALABRAS_CARTA:
        hallazgos.append(
            Hallazgo(
                "largo", f"La carta tiene {palabras_carta} palabras (máximo {MAX_PALABRAS_CARTA})"
            )
        )

    existentes = hechos(perfil)
    if not redaccion.hechos_citados:
        hallazgos.append(Hallazgo("sin_hechos", "No cita ningún hecho del perfil"))
    hallazgos.extend(
        Hallazgo("hecho_inexistente", f"Cita el hecho {i!r}, que no existe en el perfil")
        for i in redaccion.hechos_citados
        if i not in existentes
    )

    texto = _sin_datos_de_la_oferta("\n".join([resumen, *parrafos]), empresa_oferta, titulo_oferta)
    corpus = "\n".join(textos_fuente(perfil))
    conocidos = _numeros(corpus)
    hallazgos.extend(
        Hallazgo("cifra_inventada", f"cifra {escrito} no está en el perfil")
        for numero, escrito in _numeros(texto).items()
        if numero not in conocidos
    )
    texto_n, corpus_n = normalizar(texto), normalizar(corpus)
    hallazgos.extend(
        Hallazgo("tecnologia_inventada", f"tecnología {t} no está en el perfil")
        for t in _vocabulario(perfil)
        if _aparece(texto, texto_n, t) and not _aparece(corpus, corpus_n, t)
    )
    return tuple(hallazgos)


def _con_punto(texto: str) -> str:
    texto = texto.strip()
    return texto if texto.endswith((".", "!", "?")) else f"{texto}."


def redactar_con_plantilla(
    perfil: PerfilCv, seleccion: Seleccion, oferta_titulo: str, empresa: str, idioma: Idioma
) -> Redaccion:
    """Carta de tres párrafos con texto LITERAL del perfil: sin IA, sin posibilidad de inventar.

    Resumen = el resumen base. Carta = interés en el cargo en la empresa, los logros más
    relevantes de la selección (con su texto tal cual, hasta `MAX_PALABRAS_LOGROS_PLANTILLA`)
    y un cierre. El resumen base de la persona puede superar `MAX_PALABRAS_RESUMEN` (el límite
    es para lo que escribe Claude): es su propio texto.
    """
    por_id = hechos(perfil)
    en = idioma is Idioma.EN
    titular = perfil.persona.titular.texto(idioma)

    usados: list[str] = []
    frases: list[str] = []
    palabras = 0
    for logro_id in seleccion.destacados:
        frase = _con_punto(por_id[logro_id].texto.texto(idioma))
        if usados and palabras + _palabras(frase) > MAX_PALABRAS_LOGROS_PLANTILLA:
            break
        usados.append(logro_id)
        frases.append(frase)
        palabras += _palabras(frase)

    if en:
        apertura = (
            f"I am interested in the {oferta_titulo} position at {empresa}. My profile: {titular}."
        )
        logros = "From my track record, this is closest to what you are looking for: "
        cierre = (
            f"I would welcome the chance to discuss how I can contribute to the {empresa} team. "
            "Thank you for your time and consideration."
        )
    else:
        apertura = f"Me interesa el cargo de {oferta_titulo} en {empresa}. Mi perfil: {titular}."
        logros = "De mi trayectoria, esto es lo más cercano a lo que buscan: "
        cierre = (
            f"Me gustaría conversar sobre cómo puedo aportar al equipo de {empresa}. "
            "Quedo atento a su respuesta."
        )
    return Redaccion(
        resumen=perfil.resumen_base.texto(idioma),
        parrafos_carta=(apertura, logros + " ".join(frases), cierre),
        hechos_citados=tuple(usados),
    )
