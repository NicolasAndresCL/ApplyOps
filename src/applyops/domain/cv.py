"""Perfil del CV, selección determinística y contenido de los documentos (hito 3, 0.9.0).

Los HECHOS de la persona viven solo en `perfil/perfil.yaml` y entran acá como `PerfilCv`:
cada viñeta es un `Logro` con id estable, su texto en español e inglés, sus tecnologías
y sus etiquetas. Nada de lo que sale en un CV o una carta puede venir de otro lado: Claude
solo REORDENA y REDACTA (ver `cv_redaccion.validar_redaccion`, que rechaza cifras,
tecnologías o ids que no estén acá).

`seleccionar()` decide, sin IA y de forma reproducible, qué mostrar para una oferta: dentro
de cada experiencia los logros que más calzan (entre `MIN_LOGROS` y `MAX_LOGROS`), los
proyectos más relevantes (`MAX_PROYECTOS`) y, en cada categoría de habilidades, primero lo
que la oferta pide. Los trabajos NUNCA se reordenan: el CV de alguien que cambia de empleo
no puede mentir sobre la cronología. `armar_contenido()` junta selección y redacción en
`ContenidoDocumentos`, todo ya en el idioma elegido y listo para pintar en PDF.

Cada generación se guarda como `DocumentoGenerado` (hechos citados, texto, origen, fecha y
los bytes de ambos PDF), así se puede volver a bajar exactamente lo que se envió. El
contenido viaja a JSON con `a_dict()` / `desde_dict()`. Nada de esto envía ni postula:
el PDF se descarga y el clic final es humano (ADR 0001).

Limitación conocida: los enlaces del perfil son texto, y dentro de una viñeta los enlaces
que el HTML original tenía como anclas quedan solo con su texto visible.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-01
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from applyops.domain.errores import PerfilCvInvalidoError
from applyops.domain.scoring import menciona, normalizar

# Un CV con menos de dos logros por trabajo parece vacío; con más de cinco deja de ser una
# selección (es el CV entero otra vez) y pasa de página.
MIN_LOGROS = 2
MAX_LOGROS = 5
# Tres proyectos caben junto a la experiencia sin pasar de dos páginas.
MAX_PROYECTOS = 3
# Una tecnología nombrada por la oferta pesa más que una etiqueta genérica coincidente.
PESO_TECNOLOGIA = 2
PESO_ETIQUETA = 1
# La carta cuenta 2–3 logros: más es una segunda copia del CV.
MAX_LOGROS_CARTA = 3

MESES_ES = (
    "ene.", "feb.", "mar.", "abr.", "may.", "jun.",
    "jul.", "ago.", "sept.", "oct.", "nov.", "dic.",
)  # fmt: skip
MESES_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MESES_LARGOS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip
MESES_LARGOS_EN = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
PRESENTE = {"es": "presente", "en": "present"}


class Idioma(StrEnum):
    ES = "es"
    EN = "en"


class OrigenRedaccion(StrEnum):
    CLAUDE = "claude"
    PLANTILLA = "plantilla"


@dataclass(frozen=True, slots=True)
class TextoBilingue:
    """Un texto en español y, opcionalmente, en inglés; sin `en` se usa el español."""

    es: str
    en: str = ""

    def texto(self, idioma: Idioma) -> str:
        """El texto en `idioma`; si falta la traducción, el español."""
        if idioma is Idioma.EN and self.en.strip():
            return self.en.strip()
        return self.es.strip()

    def todos(self) -> tuple[str, ...]:
        """Cada versión no vacía (el validador compara contra todas)."""
        return tuple(t.strip() for t in (self.es, self.en) if t.strip())


@dataclass(frozen=True, slots=True)
class Persona:
    nombre: str
    titular: TextoBilingue
    ubicacion: TextoBilingue
    email: str = ""
    telefono: str = ""
    enlaces: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Logro:
    """Una viñeta del CV: el hecho mínimo que se puede citar. `id` es único en todo el perfil.

    `grupo` es el subtítulo bajo el que se muestra dentro de su experiencia (un trabajo con
    varios proyectos); los logros del mismo grupo se muestran juntos.
    """

    id: str
    texto: TextoBilingue
    tecnologias: tuple[str, ...] = ()
    etiquetas: tuple[str, ...] = ()
    grupo: TextoBilingue | None = None


@dataclass(frozen=True, slots=True)
class Experiencia:
    id: str
    empresa: str
    cargo: TextoBilingue
    desde: date
    hasta: date | None  # None = hasta hoy
    logros: tuple[Logro, ...]
    stack: tuple[str, ...] = ()
    contexto: TextoBilingue | None = None
    destacado: TextoBilingue | None = None  # franja de cifras de impacto


@dataclass(frozen=True, slots=True)
class Proyecto:
    id: str
    nombre: TextoBilingue
    logros: tuple[Logro, ...]
    tecnologias: tuple[str, ...] = ()
    descripcion: TextoBilingue | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class GrupoHabilidades:
    """Una fila de la tabla de habilidades. Los ítems son bilingües («CI desde el día uno»)."""

    categoria: TextoBilingue
    items: tuple[TextoBilingue, ...]


@dataclass(frozen=True, slots=True)
class PerfilCv:
    """Todos los hechos de la persona. Valida que los ids sean únicos en todo el perfil."""

    persona: Persona
    resumen_base: TextoBilingue
    experiencias: tuple[Experiencia, ...]
    proyectos: tuple[Proyecto, ...] = ()
    habilidades: tuple[GrupoHabilidades, ...] = ()
    formacion: tuple[TextoBilingue, ...] = ()
    idiomas: tuple[TextoBilingue, ...] = ()
    certificaciones: tuple[TextoBilingue, ...] = ()

    def __post_init__(self) -> None:
        if not self.persona.nombre.strip():
            raise PerfilCvInvalidoError("La persona necesita un nombre")
        if not self.resumen_base.es.strip():
            raise PerfilCvInvalidoError("El resumen base necesita al menos el texto en español")
        vistos: set[str] = set()
        ids = [e.id for e in self.experiencias] + [p.id for p in self.proyectos]
        ids += [lg.id for lg in _todos_los_logros(self)]
        for id_ in ids:
            if not id_.strip():
                raise PerfilCvInvalidoError("Hay un id vacío en el perfil")
            if id_ in vistos:
                raise PerfilCvInvalidoError(f"El id {id_!r} está repetido en el perfil")
            vistos.add(id_)
        for e in self.experiencias:
            if e.hasta is not None and e.hasta < e.desde:
                raise PerfilCvInvalidoError(f"La experiencia {e.id!r} termina antes de empezar")
        for lg in _todos_los_logros(self):
            if not lg.texto.es.strip():
                raise PerfilCvInvalidoError(f"El logro {lg.id!r} no tiene texto en español")


def _todos_los_logros(perfil: PerfilCv) -> list[Logro]:
    return [lg for e in perfil.experiencias for lg in e.logros] + [
        lg for p in perfil.proyectos for lg in p.logros
    ]


def hechos(perfil: PerfilCv) -> dict[str, Logro]:
    """Mapa id → logro: lo único que un texto adaptado puede citar."""
    return {lg.id: lg for lg in _todos_los_logros(perfil)}


def termino_base(item: str) -> str:
    """«Docker (multi-stage, no-root)» → «Docker»: el término que una oferta nombraría."""
    return item.split(" (")[0].strip()


def tecnologias_perfil(perfil: PerfilCv) -> tuple[str, ...]:
    """Toda tecnología declarada en el perfil (logros, stacks, proyectos y habilidades)."""
    vistas: dict[str, str] = {}
    declaradas = [t for lg in _todos_los_logros(perfil) for t in lg.tecnologias]
    declaradas += [t for e in perfil.experiencias for t in e.stack]
    declaradas += [t for p in perfil.proyectos for t in p.tecnologias]
    declaradas += [termino_base(t) for g in perfil.habilidades for i in g.items for t in i.todos()]
    for t in declaradas:
        vistas.setdefault(normalizar(t), t)
    return tuple(vistas.values())


def textos_fuente(perfil: PerfilCv) -> tuple[str, ...]:
    """Todo texto del perfil, en ambos idiomas: el corpus contra el que se valida lo redactado."""
    textos: list[str] = [perfil.persona.nombre]
    for bilingue in (perfil.persona.titular, perfil.persona.ubicacion, perfil.resumen_base):
        textos.extend(bilingue.todos())
    for e in perfil.experiencias:
        textos.append(e.empresa)
        textos.extend(e.cargo.todos())
        textos.extend(e.contexto.todos() if e.contexto else ())
        textos.extend(e.destacado.todos() if e.destacado else ())
        textos.extend(e.stack)
        textos.extend(str(a.year) for a in (e.desde, e.hasta) if a is not None)
    for p in perfil.proyectos:
        textos.extend(p.nombre.todos())
        textos.extend(p.descripcion.todos() if p.descripcion else ())
        textos.extend(p.tecnologias)
    for lg in _todos_los_logros(perfil):
        textos.extend(lg.texto.todos())
        textos.extend(lg.tecnologias)
        textos.extend(lg.grupo.todos() if lg.grupo else ())
    for g in perfil.habilidades:
        textos.extend(g.categoria.todos())
        textos.extend(t for i in g.items for t in i.todos())
    for b in (*perfil.formacion, *perfil.idiomas, *perfil.certificaciones):
        textos.extend(b.todos())
    return tuple(textos)


# --- Selección determinística ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SeleccionExperiencia:
    experiencia_id: str
    logro_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SeleccionProyecto:
    proyecto_id: str
    logro_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Seleccion:
    """Qué se muestra para una oferta, solo con ids (los textos salen del perfil)."""

    idioma: Idioma
    experiencias: tuple[SeleccionExperiencia, ...]
    proyectos: tuple[SeleccionProyecto, ...]
    # Items de cada categoría de `perfil.habilidades` (mismo orden), lo que pide la oferta primero.
    habilidades: tuple[tuple[str, ...], ...]
    # Los logros más relevantes de lo seleccionado: lo que cuenta la carta.
    destacados: tuple[str, ...]
    tecnologias_oferta: tuple[str, ...]

    @property
    def logro_ids(self) -> tuple[str, ...]:
        ids = [i for e in self.experiencias for i in e.logro_ids]
        return tuple(ids + [i for p in self.proyectos for i in p.logro_ids])


def _puntuar_logro(logro: Logro, texto: str, techs: frozenset[str]) -> int:
    """Coincidencias del logro con la oferta: tecnologías (peso 2) y etiquetas (peso 1)."""
    puntos = 0
    for t in logro.tecnologias:
        if normalizar(t) in techs or menciona(texto, t):
            puntos += PESO_TECNOLOGIA
    for etiqueta in logro.etiquetas:
        if menciona(texto, etiqueta):
            puntos += PESO_ETIQUETA
    return puntos


def _agrupar(logros: list[Logro]) -> list[Logro]:
    """Junta los logros del mismo grupo (subtítulo), en el orden en que aparece cada grupo."""
    por_grupo: dict[str | None, list[Logro]] = {}
    for lg in logros:
        por_grupo.setdefault(lg.grupo.es if lg.grupo else None, []).append(lg)
    return [lg for grupo in por_grupo.values() for lg in grupo]


def seleccionar(
    perfil: PerfilCv, oferta_texto: str, oferta_tecnologias: tuple[str, ...], idioma: Idioma
) -> Seleccion:
    """Elige y ordena lo que se muestra para la oferta. Misma entrada, misma salida.

    Dentro de cada experiencia ordena los logros por relevancia (empate: orden original) y se
    queda con los que calzan, entre `MIN_LOGROS` y `MAX_LOGROS` (si la experiencia tiene menos,
    todos). Las experiencias conservan el orden del perfil. Los proyectos se ordenan por la
    relevancia de sus logros y tecnologías (máximo `MAX_PROYECTOS`). En cada categoría de
    habilidades van primero las que nombra la oferta.
    """
    texto = normalizar(oferta_texto)
    techs = frozenset(normalizar(t) for t in oferta_tecnologias)
    puntajes = {lg.id: _puntuar_logro(lg, texto, techs) for lg in _todos_los_logros(perfil)}

    def elegir(logros: tuple[Logro, ...], tope: int) -> list[Logro]:
        ordenados = sorted(enumerate(logros), key=lambda par: (-puntajes[par[1].id], par[0]))
        cuantos = sum(1 for _, lg in ordenados if puntajes[lg.id] > 0)
        return [lg for _, lg in ordenados[: min(len(logros), max(MIN_LOGROS, min(cuantos, tope)))]]

    experiencias = tuple(
        SeleccionExperiencia(e.id, tuple(lg.id for lg in _agrupar(elegir(e.logros, MAX_LOGROS))))
        for e in perfil.experiencias
    )

    def relevancia(p: Proyecto) -> int:
        propias = sum(PESO_TECNOLOGIA for t in p.tecnologias if normalizar(t) in techs)
        return propias + sum(puntajes[lg.id] for lg in p.logros)

    ordenados_p = sorted(enumerate(perfil.proyectos), key=lambda par: (-relevancia(par[1]), par[0]))
    proyectos = tuple(
        SeleccionProyecto(
            p.id, tuple(lg.id for lg in sorted(p.logros, key=lambda x: -puntajes[x.id]))
        )
        for _, p in ordenados_p[:MAX_PROYECTOS]
    )

    def pide_la_oferta(item: str) -> bool:
        base = termino_base(item)
        return normalizar(base) in techs or menciona(texto, base)

    habilidades = tuple(
        # `sorted` es estable: lo que no pide la oferta conserva su orden.
        tuple(
            sorted((i.texto(idioma) for i in g.items), key=lambda i: 0 if pide_la_oferta(i) else 1)
        )
        for g in perfil.habilidades
    )
    elegidos = [i for e in experiencias for i in e.logro_ids] + [
        i for p in proyectos for i in p.logro_ids
    ]
    destacados = sorted(enumerate(elegidos), key=lambda par: (-puntajes[par[1]], par[0]))
    return Seleccion(
        idioma=idioma,
        experiencias=experiencias,
        proyectos=proyectos,
        habilidades=habilidades,
        destacados=tuple(i for _, i in destacados[:MAX_LOGROS_CARTA]),
        tecnologias_oferta=oferta_tecnologias,
    )


# --- Lo que se le pide a quien redacta --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Redaccion:
    """Lo que reescribe Claude (o la plantilla): resumen y párrafos de la carta, con sus hechos."""

    resumen: str
    parrafos_carta: tuple[str, ...]
    hechos_citados: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HechoContexto:
    id: str
    texto: str
    tecnologias: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ContextoRedaccion:
    """Todo lo que ve el redactor. A propósito NO lleva email, teléfono ni enlaces."""

    idioma: Idioma
    oferta_titulo: str
    empresa: str
    oferta_descripcion: str
    oferta_tecnologias: tuple[str, ...]
    titular: str
    resumen_base: str
    hechos: tuple[HechoContexto, ...]
    habilidades: tuple[str, ...]


def construir_contexto(
    perfil: PerfilCv, seleccion: Seleccion, titulo: str, empresa: str, descripcion: str
) -> ContextoRedaccion:
    """Arma el contexto del redactor con los hechos seleccionados, en el idioma elegido."""
    por_id = hechos(perfil)
    idioma = seleccion.idioma
    return ContextoRedaccion(
        idioma=idioma,
        oferta_titulo=titulo,
        empresa=empresa,
        oferta_descripcion=descripcion,
        oferta_tecnologias=seleccion.tecnologias_oferta,
        titular=perfil.persona.titular.texto(idioma),
        resumen_base=perfil.resumen_base.texto(idioma),
        hechos=tuple(
            HechoContexto(i, por_id[i].texto.texto(idioma), por_id[i].tecnologias)
            for i in seleccion.logro_ids
        ),
        habilidades=tuple(i for grupo in seleccion.habilidades for i in grupo),
    )


# --- Contenido de los documentos --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LogroCv:
    id: str
    texto: str
    grupo: str | None = None


@dataclass(frozen=True, slots=True)
class ExperienciaCv:
    id: str
    empresa: str
    cargo: str
    periodo: str
    logros: tuple[LogroCv, ...]
    stack: tuple[str, ...] = ()
    contexto: str | None = None
    destacado: str | None = None


@dataclass(frozen=True, slots=True)
class ProyectoCv:
    id: str
    nombre: str
    logros: tuple[LogroCv, ...]
    tecnologias: tuple[str, ...] = ()
    descripcion: str | None = None
    url: str | None = None


@dataclass(frozen=True, slots=True)
class GrupoHabilidadesCv:
    categoria: str
    items: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CartaCv:
    empresa: str
    cargo: str
    saludo: str
    parrafos: tuple[str, ...]
    despedida: str
    firma: str
    fecha: str


@dataclass(frozen=True, slots=True)
class ContenidoDocumentos:
    """Todo lo necesario para pintar el CV y la carta: ya en el idioma y sin lógica pendiente."""

    idioma: Idioma
    nombre: str
    titular: str
    ubicacion: str
    email: str
    telefono: str
    enlaces: tuple[str, ...]
    resumen: str
    experiencias: tuple[ExperienciaCv, ...]
    proyectos: tuple[ProyectoCv, ...]
    habilidades: tuple[GrupoHabilidadesCv, ...]
    formacion: tuple[str, ...]
    idiomas: tuple[str, ...]
    certificaciones: tuple[str, ...]
    carta: CartaCv

    def a_dict(self) -> dict[str, Any]:
        """Dict listo para JSON (tuplas como listas)."""
        datos = asdict(self)
        datos["idioma"] = self.idioma.value
        return datos

    @classmethod
    def desde_dict(cls, d: dict[str, Any]) -> ContenidoDocumentos:
        """Inversa de `a_dict()` (lo que se lee de la base)."""

        def logros(filas: list[dict[str, Any]]) -> tuple[LogroCv, ...]:
            return tuple(LogroCv(f["id"], f["texto"], f.get("grupo")) for f in filas)

        return cls(
            idioma=Idioma(d["idioma"]),
            nombre=d["nombre"],
            titular=d["titular"],
            ubicacion=d["ubicacion"],
            email=d["email"],
            telefono=d["telefono"],
            enlaces=tuple(d["enlaces"]),
            resumen=d["resumen"],
            experiencias=tuple(
                ExperienciaCv(
                    id=e["id"],
                    empresa=e["empresa"],
                    cargo=e["cargo"],
                    periodo=e["periodo"],
                    logros=logros(e["logros"]),
                    stack=tuple(e["stack"]),
                    contexto=e.get("contexto"),
                    destacado=e.get("destacado"),
                )
                for e in d["experiencias"]
            ),
            proyectos=tuple(
                ProyectoCv(
                    id=p["id"],
                    nombre=p["nombre"],
                    logros=logros(p["logros"]),
                    tecnologias=tuple(p["tecnologias"]),
                    descripcion=p.get("descripcion"),
                    url=p.get("url"),
                )
                for p in d["proyectos"]
            ),
            habilidades=tuple(
                GrupoHabilidadesCv(h["categoria"], tuple(h["items"])) for h in d["habilidades"]
            ),
            formacion=tuple(d["formacion"]),
            idiomas=tuple(d["idiomas"]),
            certificaciones=tuple(d["certificaciones"]),
            carta=CartaCv(
                empresa=d["carta"]["empresa"],
                cargo=d["carta"]["cargo"],
                saludo=d["carta"]["saludo"],
                parrafos=tuple(d["carta"]["parrafos"]),
                despedida=d["carta"]["despedida"],
                firma=d["carta"]["firma"],
                fecha=d["carta"]["fecha"],
            ),
        )


@dataclass(frozen=True, slots=True)
class DocumentoGenerado:
    """Una versión generada para una postulación: lo redactado y los dos PDF tal como salieron."""

    id: str
    postulacion_id: str
    creado_en: datetime
    idioma: Idioma
    origen: OrigenRedaccion
    modelo: str | None
    motivo_respaldo: str | None
    contenido: ContenidoDocumentos
    hechos_citados: tuple[str, ...]
    cv_pdf: bytes
    carta_pdf: bytes


# --- Fechas y nombres ------------------------------------------------------------------------


def formatear_periodo(desde: date, hasta: date | None, idioma: Idioma) -> str:
    """«mar. 2026 – presente» / «Mar 2026 – present»."""
    meses = MESES_EN if idioma is Idioma.EN else MESES_ES

    def corto(d: date) -> str:
        return f"{meses[d.month - 1]} {d.year}"

    final = corto(hasta) if hasta is not None else PRESENTE[idioma.value]
    return f"{corto(desde)} – {final}"


def fecha_larga(dia: date, idioma: Idioma) -> str:
    """«1 de diciembre de 2026» / «December 1, 2026» (la fecha de la carta)."""
    if idioma is Idioma.EN:
        return f"{MESES_LARGOS_EN[dia.month - 1]} {dia.day}, {dia.year}"
    return f"{dia.day} de {MESES_LARGOS_ES[dia.month - 1]} de {dia.year}"


def nombre_archivo(prefijo: str, empresa: str, dia: date) -> str:
    """`CV_<Empresa_saneada>_<AAAA-MM-DD>.pdf`: ASCII, sin espacios ni símbolos de ruta."""
    ascii_ = unicodedata.normalize("NFKD", empresa).encode("ascii", "ignore").decode()
    saneada = re.sub(r"[^A-Za-z0-9]+", "_", ascii_).strip("_") or "empresa"
    return f"{prefijo}_{saneada}_{dia.isoformat()}.pdf"


def _logros_cv(
    ids: tuple[str, ...], por_id: dict[str, Logro], idioma: Idioma
) -> tuple[LogroCv, ...]:
    return tuple(
        LogroCv(i, por_id[i].texto.texto(idioma), _o_none(por_id[i].grupo, idioma)) for i in ids
    )


def armar_contenido(
    perfil: PerfilCv,
    seleccion: Seleccion,
    redaccion: Redaccion,
    titulo_oferta: str,
    empresa: str,
    dia: date,
) -> ContenidoDocumentos:
    """Junta lo seleccionado y lo redactado en el contenido final, ya en el idioma elegido."""
    idioma = seleccion.idioma
    por_id = hechos(perfil)
    experiencias = {e.id: e for e in perfil.experiencias}
    proyectos = {p.id: p for p in perfil.proyectos}
    nombre = perfil.persona.nombre
    es_ingles = idioma is Idioma.EN
    return ContenidoDocumentos(
        idioma=idioma,
        nombre=nombre,
        titular=perfil.persona.titular.texto(idioma),
        ubicacion=perfil.persona.ubicacion.texto(idioma),
        email=perfil.persona.email,
        telefono=perfil.persona.telefono,
        enlaces=perfil.persona.enlaces,
        resumen=redaccion.resumen,
        experiencias=tuple(
            ExperienciaCv(
                id=s.experiencia_id,
                empresa=experiencias[s.experiencia_id].empresa,
                cargo=experiencias[s.experiencia_id].cargo.texto(idioma),
                periodo=formatear_periodo(
                    experiencias[s.experiencia_id].desde,
                    experiencias[s.experiencia_id].hasta,
                    idioma,
                ),
                logros=_logros_cv(s.logro_ids, por_id, idioma),
                stack=experiencias[s.experiencia_id].stack,
                contexto=_o_none(experiencias[s.experiencia_id].contexto, idioma),
                destacado=_o_none(experiencias[s.experiencia_id].destacado, idioma),
            )
            for s in seleccion.experiencias
        ),
        proyectos=tuple(
            ProyectoCv(
                id=s.proyecto_id,
                nombre=proyectos[s.proyecto_id].nombre.texto(idioma),
                logros=_logros_cv(s.logro_ids, por_id, idioma),
                tecnologias=proyectos[s.proyecto_id].tecnologias,
                descripcion=_o_none(proyectos[s.proyecto_id].descripcion, idioma),
                url=proyectos[s.proyecto_id].url,
            )
            for s in seleccion.proyectos
        ),
        habilidades=tuple(
            GrupoHabilidadesCv(g.categoria.texto(idioma), items)
            for g, items in zip(perfil.habilidades, seleccion.habilidades, strict=True)
        ),
        formacion=tuple(b.texto(idioma) for b in perfil.formacion),
        idiomas=tuple(b.texto(idioma) for b in perfil.idiomas),
        certificaciones=tuple(b.texto(idioma) for b in perfil.certificaciones),
        carta=CartaCv(
            empresa=empresa,
            cargo=titulo_oferta,
            saludo=f"Dear {empresa} team," if es_ingles else f"Estimado equipo de {empresa}:",
            parrafos=redaccion.parrafos_carta,
            despedida="Sincerely," if es_ingles else "Atentamente,",
            firma=nombre,
            fecha=fecha_larga(dia, idioma),
        ),
    )


def _o_none(texto: TextoBilingue | None, idioma: Idioma) -> str | None:
    return texto.texto(idioma) if texto else None
