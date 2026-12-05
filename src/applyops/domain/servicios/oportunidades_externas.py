"""Oportunidades externas del módulo Servicios: licitaciones y encargos freelance con su puntaje.

Una `OportunidadExterna` es lo que una fuente pública publicó (Mercado Público, Get on Board en
modalidad freelance), normalizado e independiente de la fuente. Se puntúa 0–100 contra
`CriteriosOportunidades` con `puntuar_oportunidad()`, función pura y explicable como el scoring de
ofertas (ADR 0002): cuatro componentes —palabras, monto, plazo y región— cada uno con su detalle
legible. Una palabra clave en el TÍTULO pesa `multiplicador_titulo` veces más que en la
descripción: el título dice de qué ES el encargo; la descripción suele listar todo el stack del
cliente (un encargo .NET que menciona Docker y Kubernetes no debe ganarle a uno cuyo título dice
Python). Nada de esto contacta a nadie ni crea nada en el embudo: llevarla ahí es un clic humano
(ADR 0003, ADR 0007).

Reglas de diseño heredadas del scoring de ofertas:
- **Lo desconocido no es cero.** Muchas licitaciones no publican el monto (`MontoEstimado` en 0 o
  nulo) y otras no traen región: un dato ausente vale la mitad del componente y se marca, no hunde
  la oportunidad. Lo mismo con un monto en una moneda sin rango definido (UF, UTM, EUR): no se
  convierte, se deja a la mitad.
- **Descartar no borra.** Palabra excluida en el título, cierre ya pasado o tipo no permitido dejan
  total 0 con su motivo, pero el desglose queda visible para revisar por qué.

Minimización de datos: el modelo guarda organismo, unidad y región del comprador, y NADA de las
personas (RUT, nombre ni cargo del usuario responsable): no hacen falta para decidir si ofertar.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from applyops.domain.errores import (
    CriteriosOportunidadesInvalidosError,
    OportunidadExternaInvalidaError,
    PerfilInvalidoError,
)
from applyops.domain.perfil import PUNTAJE_MAXIMO, Skill
from applyops.domain.scoring import (
    FRACCION_DATO_DESCONOCIDO,
    Componente,
    Puntaje,
    menciona,
    normalizar,
)

FUENTE_MERCADO_PUBLICO = "mercadopublico"
FUENTE_GETONBOARD_FREELANCE = "getonboard_freelance"
FUENTES_OPORTUNIDADES = (FUENTE_MERCADO_PUBLICO, FUENTE_GETONBOARD_FREELANCE)
# Valor de `tipo` para los encargos de Get on Board (Mercado Público usa L1, LE, LP…).
TIPO_FREELANCE = "freelance"
SEGUNDOS_POR_DIA = 86_400
# Más que esto ya no cambia nada útil (una palabra de peso 1 en el título satura casi cualquier
# `saturacion_palabras` razonable) y un valor desbocado en el YAML no debe tumbar la recolección.
MULTIPLICADOR_TITULO_MAXIMO = 10
# Largo del título que se guarda y, por eso, el que se puntúa: así recolectar y re-puntuar (que lee
# lo guardado) ven el mismo texto. La descripción completa se guarda entera y cuenta igual.
LARGO_MAXIMO_TITULO = 500

# El puntaje de una oportunidad externa es un `Puntaje` como el de las ofertas: mismo total,
# mismo desglose por componente y mismo motivo de descarte.
PuntajeOportunidad = Puntaje


@dataclass(frozen=True, slots=True)
class OportunidadExterna:
    """Una licitación o encargo tal como lo publicó la fuente, ya normalizado.

    `monto` y `moneda` van tal cual los informa la fuente (CLP, CLF = UF, USD, UTM…), sin
    convertir: convertir exige un tipo de cambio de una fecha y esconde un dato. `monto` es
    None cuando la fuente no lo publica (nunca cero). `comprador` es el organismo o la empresa.
    """

    fuente: str
    id_externo: str
    titulo: str
    comprador: str
    url: str
    descripcion: str = ""
    unidad: str | None = None
    region: str | None = None
    tipo: str | None = None
    monto: float | None = None
    moneda: str | None = None
    publicada_en: datetime | None = None
    cierra_en: datetime | None = None

    def __post_init__(self) -> None:
        for campo in ("fuente", "id_externo", "titulo", "comprador", "url"):
            if not getattr(self, campo).strip():
                raise OportunidadExternaInvalidaError(f"La oportunidad no tiene {campo}")
        if self.monto is not None and self.monto < 0:
            raise OportunidadExternaInvalidaError(f"Monto negativo: {self.monto}")

    @property
    def clave(self) -> str:
        """Clave natural e idempotente: la misma licitación recolectada dos veces no se duplica."""
        return f"{self.fuente}:{self.id_externo}"


@dataclass(frozen=True, slots=True)
class OportunidadPuntuada:
    """La oportunidad con su puntaje y su historia en la bandeja.

    `vista_por_primera_vez` no cambia nunca; `vista_por_ultima_vez` sube en cada recolección que
    la trae. `vencida_en` se fija cuando una recolección COMPLETA de su fuente ya no la trae (se
    cerró o se despublicó) y vuelve a None si reaparece. `oportunidad_embudo_id` es la oportunidad
    del embudo a la que se llevó, o None si aún no.
    """

    oportunidad: OportunidadExterna
    puntaje: PuntajeOportunidad
    vista_por_primera_vez: datetime
    vista_por_ultima_vez: datetime
    vencida_en: datetime | None = None
    oportunidad_embudo_id: str | None = None

    @property
    def vencida(self) -> bool:
        return self.vencida_en is not None

    @property
    def descartada_motivo(self) -> str | None:
        return self.puntaje.descarte


@dataclass(frozen=True, slots=True)
class RangoMonto:
    """Rango de montos que interesa en una moneda (ambos extremos incluidos)."""

    minimo: int
    maximo: int

    def __post_init__(self) -> None:
        if self.minimo < 0 or self.maximo < self.minimo:
            raise CriteriosOportunidadesInvalidosError(
                f"Rango de montos inválido: {self.minimo}–{self.maximo}"
            )


@dataclass(frozen=True, slots=True)
class PesosOportunidades:
    """Puntos máximos de cada componente. Deben sumar 100 para que el total sea un porcentaje."""

    palabras: int = 50
    monto: int = 25
    plazo: int = 15
    region: int = 10

    def __post_init__(self) -> None:
        pesos = {
            "palabras": self.palabras, "monto": self.monto,
            "plazo": self.plazo, "region": self.region,
        }  # fmt: skip
        negativos = [nombre for nombre, valor in pesos.items() if valor < 0]
        if negativos:
            raise CriteriosOportunidadesInvalidosError(f"Pesos negativos: {', '.join(negativos)}")
        suma = sum(pesos.values())
        if suma != PUNTAJE_MAXIMO:
            raise CriteriosOportunidadesInvalidosError(
                f"Los pesos deben sumar {PUNTAJE_MAXIMO}, suman {suma}"
            )


@dataclass(frozen=True, slots=True)
class CriteriosOportunidades:
    """Qué licitaciones y encargos valen la pena para vender apps llave en mano.

    - `palabras`: términos con peso 1–3 (las mismas `Skill` del perfil de ofertas) que se buscan
      en título y descripción; `saturacion_palabras` es la suma de pesos que ya da el 100 % del
      componente, para que una descripción que lista de todo no gane a una precisa.
    - `multiplicador_titulo`: cuántas veces cuenta el peso de una palabra que aparece en el título
      (1 = igual que en la descripción; tope `MULTIPLICADOR_TITULO_MAXIMO`). Una palabra cuenta
      una sola vez: en el título si está ahí.
    - `palabras_excluidas`: si aparecen en el TÍTULO, la oportunidad se descarta (obra, aseo…).
    - `montos`: rango de interés por moneda. Sin rango para la moneda, el monto vale la mitad.
    - `tipos_permitidos`: tipos que no se descartan (L1, LE, freelance…). Un tipo desconocido
      (None) no se descarta.
    - `dias_minimos_preparacion`: días de margen hasta el cierre para preparar una oferta.
    - `regiones`: regiones aceptadas; vacío = todas.
    """

    palabras: tuple[Skill, ...]
    saturacion_palabras: int = 10
    palabras_excluidas: tuple[str, ...] = ()
    montos: Mapping[str, RangoMonto] = field(default_factory=dict)
    tipos_permitidos: tuple[str, ...] = ("L1", "LE", TIPO_FREELANCE)
    dias_minimos_preparacion: int = 5
    regiones: tuple[str, ...] = ()
    pesos: PesosOportunidades = field(default_factory=PesosOportunidades)
    # Al FINAL a propósito: insertarlo antes correría la posición de los campos existentes.
    multiplicador_titulo: int = 2

    def __post_init__(self) -> None:
        if not self.palabras:
            raise CriteriosOportunidadesInvalidosError("Se necesita al menos una palabra clave")
        if self.saturacion_palabras < 1:
            raise CriteriosOportunidadesInvalidosError("saturacion_palabras debe ser ≥ 1")
        if not 1 <= self.multiplicador_titulo <= MULTIPLICADOR_TITULO_MAXIMO:
            raise CriteriosOportunidadesInvalidosError(
                f"multiplicador_titulo debe estar entre 1 y {MULTIPLICADOR_TITULO_MAXIMO}"
            )
        if self.dias_minimos_preparacion < 0:
            raise CriteriosOportunidadesInvalidosError("dias_minimos_preparacion debe ser ≥ 0")

    def terminos_de_interes(self) -> tuple[str, ...]:
        """Todas las formas de las palabras clave: sirve a las fuentes para prefiltrar."""
        return tuple(t for palabra in self.palabras for t in palabra.terminos)


def construir_palabra(nombre: str, peso: int, sinonimos: tuple[str, ...]) -> Skill:
    """`Skill` con el error de este módulo: un peso fuera de 1–3 es un criterio inválido."""
    try:
        return Skill(nombre, peso, sinonimos)
    except PerfilInvalidoError as error:
        raise CriteriosOportunidadesInvalidosError(str(error)) from error


def dias_hasta_cierre(oportunidad: OportunidadExterna, hoy: datetime) -> float | None:
    """Días (con decimales) que faltan para el cierre; negativo si ya pasó; None sin fecha."""
    if oportunidad.cierra_en is None:
        return None
    return (oportunidad.cierra_en - hoy).total_seconds() / SEGUNDOS_POR_DIA


def puntuar_oportunidad(
    oportunidad: OportunidadExterna, criterios: CriteriosOportunidades, hoy: datetime
) -> PuntajeOportunidad:
    """Puntúa una oportunidad. Determinista: misma entrada y mismo `hoy`, mismo puntaje."""
    dias = dias_hasta_cierre(oportunidad, hoy)
    componentes = (
        _palabras(oportunidad, criterios),
        _monto(oportunidad, criterios),
        _plazo(dias, criterios),
        _region(oportunidad, criterios),
    )
    descarte = _motivo_descarte(oportunidad, criterios, dias)
    if descarte is not None:
        return PuntajeOportunidad(total=0, componentes=componentes, descarte=descarte)
    total = round(sum(c.puntos for c in componentes))
    return PuntajeOportunidad(total=max(0, min(PUNTAJE_MAXIMO, total)), componentes=componentes)


def _motivo_descarte(
    oportunidad: OportunidadExterna, criterios: CriteriosOportunidades, dias: float | None
) -> str | None:
    titulo = normalizar(oportunidad.titulo[:LARGO_MAXIMO_TITULO])
    for palabra in criterios.palabras_excluidas:
        if menciona(titulo, palabra):
            return f"El título contiene «{palabra}»"
    if dias is not None and dias <= 0:
        return "El plazo de cierre ya pasó"
    permitidos = {normalizar(t) for t in criterios.tipos_permitidos}
    if oportunidad.tipo is not None and normalizar(oportunidad.tipo) not in permitidos:
        return f"Tipo «{oportunidad.tipo}» no permitido"
    return None


def _palabras(oportunidad: OportunidadExterna, criterios: CriteriosOportunidades) -> Componente:
    maximo = criterios.pesos.palabras
    titulo = normalizar(oportunidad.titulo[:LARGO_MAXIMO_TITULO])
    descripcion = normalizar(oportunidad.descripcion)
    en_titulo: list[Skill] = []
    en_descripcion: list[Skill] = []
    for palabra in criterios.palabras:
        if any(menciona(titulo, t) for t in palabra.terminos):
            en_titulo.append(palabra)
        elif any(menciona(descripcion, t) for t in palabra.terminos):
            en_descripcion.append(palabra)
    multiplicador = criterios.multiplicador_titulo
    suma = multiplicador * sum(p.peso for p in en_titulo) + sum(p.peso for p in en_descripcion)
    fraccion = min(1.0, suma / criterios.saturacion_palabras)
    partes = []
    if en_titulo:
        veces = f" (×{multiplicador})" if multiplicador > 1 else ""
        partes.append(f"En el título{veces}: " + ", ".join(p.nombre for p in en_titulo))
    if en_descripcion:
        partes.append("En la descripción: " + ", ".join(p.nombre for p in en_descripcion))
    detalle = " · ".join(partes) if partes else "No menciona ninguna palabra clave"
    return Componente("palabras", maximo * fraccion, maximo, detalle)


def _monto(oportunidad: OportunidadExterna, criterios: CriteriosOportunidades) -> Componente:
    maximo = criterios.pesos.monto
    mitad = maximo * FRACCION_DATO_DESCONOCIDO
    monto, moneda = oportunidad.monto, oportunidad.moneda
    if monto is None:
        return Componente("monto", mitad, maximo, "Monto no publicado")
    texto = f"{moneda or '?'} {_miles(monto)}"
    rango = criterios.montos.get((moneda or "").upper())
    if rango is None:
        return Componente("monto", mitad, maximo, f"{texto}: sin rango definido para esa moneda")
    ventana = f"rango {_miles(rango.minimo)}–{_miles(rango.maximo)}"
    if rango.minimo <= monto <= rango.maximo:
        return Componente("monto", maximo, maximo, f"{texto}: dentro de tu {ventana}")
    if monto < rango.minimo:
        fraccion = monto / rango.minimo if rango.minimo else 0.0
        return Componente("monto", maximo * fraccion, maximo, f"{texto}: bajo tu {ventana}")
    return Componente(
        "monto", maximo * (rango.maximo / monto), maximo, f"{texto}: sobre tu {ventana}"
    )


def _plazo(dias: float | None, criterios: CriteriosOportunidades) -> Componente:
    maximo = criterios.pesos.plazo
    if dias is None:
        return Componente(
            "plazo", maximo * FRACCION_DATO_DESCONOCIDO, maximo, "Sin fecha de cierre"
        )
    minimo = criterios.dias_minimos_preparacion
    if dias <= 0:
        return Componente("plazo", 0.0, maximo, "El plazo de cierre ya pasó")
    if dias >= minimo:
        return Componente("plazo", maximo, maximo, f"Cierra en {dias:.0f} días (mínimo {minimo})")
    fraccion = dias / minimo
    return Componente(
        "plazo",
        maximo * fraccion,
        maximo,
        f"Cierra en {dias:.1f} días: menos de los {minimo} de margen",
    )


def _region(oportunidad: OportunidadExterna, criterios: CriteriosOportunidades) -> Componente:
    maximo = criterios.pesos.region
    if not criterios.regiones:
        return Componente("region", maximo, maximo, "Sin restricción de región")
    if oportunidad.region is None:
        return Componente(
            "region", maximo * FRACCION_DATO_DESCONOCIDO, maximo, "Región no informada"
        )
    region = normalizar(oportunidad.region)
    if any(menciona(region, aceptada) for aceptada in criterios.regiones):
        return Componente("region", maximo, maximo, oportunidad.region)
    return Componente("region", 0.0, maximo, f"{oportunidad.region}: fuera de tus regiones")


def _miles(valor: float) -> str:
    """Separador de miles chileno; los decimales solo si el monto los tiene (UF, USD)."""
    if float(valor).is_integer():
        return f"{int(valor):,}".replace(",", ".")
    entero, _, decimales = f"{valor:,.2f}".partition(".")
    return f"{entero.replace(',', '.')},{decimales}"
