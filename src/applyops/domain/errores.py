"""Errores tipados del dominio de ApplyOps.

Cada error es distinguible por el llamador: la API los traduce a un código HTTP
en un handler central (uno por tipo) y la recolección decide si degradar o
cortar según el tipo, sin inspeccionar mensajes.

Desde la 0.5.0 suma los errores del embudo comercial (prospectos, oportunidades
y transiciones de etapa) desde la 0.6.0 los del cotizador y desde la 0.7.0 los del seguimiento
de postulaciones (inválida, no encontrada y duplicada) y desde la 0.8.0 los de los
contratos de mantención (inválido, no encontrado, duplicado y oportunidad no ganada) y desde la
0.9.0 los del CV y la carta adaptados (perfil sin configurar o inválido, documento no
encontrado y el interno de redacción no disponible, que dispara el respaldo a plantilla) y desde
la 0.10.0 los de las oportunidades externas (licitaciones y freelance: no encontrada, ya llevada
al embudo, recolección en curso y criterios inválidos) y desde la 0.11.0 el de las empresas objetivo
inválidas (`perfil/empresas_objetivo.yaml` mal escrito) y desde la 0.12.0 el del resumen diario con
parámetros fuera de rango.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-04
"""

from __future__ import annotations


class ApplyOpsError(Exception):
    """Raíz de todos los errores propios: lo que no herede de acá es un bug."""

    codigo = "error_interno"


class OfertaInvalidaError(ApplyOpsError):
    """Los datos de una oferta violan una invariante (título vacío, sueldo invertido…)."""

    codigo = "oferta_invalida"


class PerfilInvalidoError(ApplyOpsError):
    """El archivo de criterios de búsqueda no existe o no cumple el esquema."""

    codigo = "perfil_invalido"


class EmpresasObjetivoInvalidasError(ApplyOpsError):
    """`perfil/empresas_objetivo.yaml` no existe (ni su ejemplo) o no cumple el esquema."""

    codigo = "empresas_objetivo_invalidas"


class FuenteNoDisponibleError(ApplyOpsError):
    """Una fuente de ofertas no respondió bien tras agotar los reintentos.

    La recolección la trata como degradación: esa fuente queda fuera del ciclo y
    las demás siguen.
    """

    codigo = "fuente_no_disponible"

    def __init__(self, fuente: str, motivo: str) -> None:
        super().__init__(f"{fuente}: {motivo}")
        self.fuente = fuente
        self.motivo = motivo


class OfertaNoEncontradaError(ApplyOpsError):
    """No existe una oferta con esa clave."""

    codigo = "oferta_no_encontrada"

    def __init__(self, clave: str) -> None:
        super().__init__(f"No existe la oferta {clave!r}")
        self.clave = clave


class RecoleccionEnCursoError(ApplyOpsError):
    """Ya hay una recolección corriendo; lanzar otra duplicaría llamadas a las fuentes."""

    codigo = "recoleccion_en_curso"

    def __init__(self) -> None:
        super().__init__("Ya hay una recolección en curso; espera a que termine")


class ProspectoInvalidoError(ApplyOpsError):
    """Un prospecto u oportunidad viola una invariante (empresa vacía, monto negativo…)."""

    codigo = "prospecto_invalido"


class ProspectoNoEncontradoError(ApplyOpsError):
    """No existe un prospecto con ese id."""

    codigo = "prospecto_no_encontrado"

    def __init__(self, id: str) -> None:
        super().__init__(f"No existe el prospecto {id!r}")
        self.id = id


class OportunidadNoEncontradaError(ApplyOpsError):
    """No existe una oportunidad con ese id."""

    codigo = "oportunidad_no_encontrada"

    def __init__(self, id: str) -> None:
        super().__init__(f"No existe la oportunidad {id!r}")
        self.id = id


class CotizacionInvalidaError(ApplyOpsError):
    """Catálogo mal armado o selección con una clave que no existe."""

    codigo = "cotizacion_invalida"


class CotizacionNoGuardadaError(ApplyOpsError):
    """La oportunidad aún no tiene una cotización guardada."""

    codigo = "cotizacion_no_guardada"

    def __init__(self, id: str) -> None:
        super().__init__(f"La oportunidad {id!r} no tiene cotización guardada")
        self.id = id


class TransicionInvalidaError(ApplyOpsError):
    """La oportunidad no puede pasar a esa etapa (o le falta lo que el paso exige)."""

    codigo = "transicion_invalida"

    def __init__(self, desde: str, hacia: str, motivo: str = "") -> None:
        detalle = f": {motivo}" if motivo else ""
        super().__init__(f"No se puede pasar de «{desde}» a «{hacia}»{detalle}")
        self.desde = desde
        self.hacia = hacia


class PostulacionInvalidaError(ApplyOpsError):
    """Una postulación viola una invariante (sin título o URL) o la nota viene vacía."""

    codigo = "postulacion_invalida"


class PostulacionNoEncontradaError(ApplyOpsError):
    """No existe una postulación con ese id (o para esa oferta)."""

    codigo = "postulacion_no_encontrada"

    def __init__(self, referencia: str, por_oferta: bool = False) -> None:
        origen = "para la oferta" if por_oferta else "con id"
        super().__init__(f"No existe una postulación {origen} {referencia!r}")
        self.referencia = referencia


class PostulacionDuplicadaError(ApplyOpsError):
    """Ya existe una postulación para esa oferta (una por oferta)."""

    codigo = "postulacion_duplicada"

    def __init__(self, oferta_clave: str) -> None:
        super().__init__(f"Ya existe una postulación para la oferta {oferta_clave!r}")
        self.oferta_clave = oferta_clave


class ContratoInvalidoError(ApplyOpsError):
    """Un contrato viola una invariante: precio, fechas hacia atrás, motivo o horas inválidos."""

    codigo = "contrato_invalido"


class ContratoNoEncontradoError(ApplyOpsError):
    """No existe un contrato con ese id."""

    codigo = "contrato_no_encontrado"

    def __init__(self, id: str) -> None:
        super().__init__(f"No existe el contrato {id!r}")
        self.id = id


class ContratoDuplicadoError(ApplyOpsError):
    """La oportunidad ya tiene un contrato que no está terminado (uno vigente por oportunidad)."""

    codigo = "contrato_duplicado"

    def __init__(self, oportunidad_id: str) -> None:
        super().__init__(f"La oportunidad {oportunidad_id!r} ya tiene un contrato sin terminar")
        self.oportunidad_id = oportunidad_id


class PerfilCvNoConfiguradoError(ApplyOpsError):
    """No existe `perfil/perfil.yaml`: sin los hechos del CV no hay nada que adaptar."""

    codigo = "perfil_cv_no_configurado"

    def __init__(self, ruta: str) -> None:
        super().__init__(
            f"No existe {ruta}: copia perfil/perfil.example.yaml a perfil/perfil.yaml "
            "y complétalo con tus datos"
        )
        self.ruta = ruta


class PerfilCvInvalidoError(ApplyOpsError):
    """El perfil del CV está mal escrito (YAML roto, campo faltante, ids repetidos)."""

    codigo = "perfil_cv_invalido"


class DocumentoNoEncontradoError(ApplyOpsError):
    """No existe un documento generado con ese id."""

    codigo = "documento_no_encontrado"

    def __init__(self, id: str) -> None:
        super().__init__(f"No existe el documento {id!r}")
        self.id = id


class RedaccionNoDisponibleError(ApplyOpsError):
    """Claude no pudo redactar (red, límite, rechazo, formato). Provoca el respaldo a plantilla.

    Es INTERNO: el caso de uso lo captura y anota `motivo`; nunca llega a HTTP.
    """

    codigo = "redaccion_no_disponible"

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class OportunidadExternaInvalidaError(ApplyOpsError):
    """Una oportunidad externa viola una invariante (sin título o comprador, monto negativo)."""

    codigo = "oportunidad_externa_invalida"


class OportunidadExternaNoEncontradaError(ApplyOpsError):
    """No existe una oportunidad externa (licitación o freelance) con esa clave."""

    codigo = "oportunidad_externa_no_encontrada"

    def __init__(self, clave: str) -> None:
        super().__init__(f"No existe la oportunidad externa {clave!r}")
        self.clave = clave


class OportunidadExternaYaEnEmbudoError(ApplyOpsError):
    """La oportunidad externa ya se llevó al embudo: llevarla dos veces duplicaría el prospecto."""

    codigo = "oportunidad_externa_ya_en_embudo"

    def __init__(self, clave: str, oportunidad_id: str) -> None:
        super().__init__(
            f"La oportunidad externa {clave!r} ya está en el embudo "
            f"(oportunidad {oportunidad_id!r})"
        )
        self.clave = clave
        self.oportunidad_id = oportunidad_id


class RecoleccionOportunidadesEnCursoError(ApplyOpsError):
    """Ya hay una recolección de oportunidades corriendo; otra duplicaría las llamadas."""

    codigo = "recoleccion_oportunidades_en_curso"

    def __init__(self) -> None:
        super().__init__("Ya hay una recolección de oportunidades en curso; espera a que termine")


class CriteriosOportunidadesInvalidosError(ApplyOpsError):
    """`perfil/oportunidades.yaml` no existe, está mal escrito o sus pesos no suman 100."""

    codigo = "criterios_oportunidades_invalidos"


class OportunidadNoGanadaError(ApplyOpsError):
    """Solo una oportunidad en «ganado» puede abrir un contrato de mantención."""

    codigo = "oportunidad_no_ganada"

    def __init__(self, oportunidad_id: str, etapa: str) -> None:
        super().__init__(
            f"La oportunidad {oportunidad_id!r} está en «{etapa}»: solo una «ganado» abre contrato"
        )
        self.oportunidad_id = oportunidad_id
        self.etapa = etapa


class AvisoInvalidoError(ApplyOpsError):
    """El resumen diario se pidió con una ventana, un tope o un puntaje mínimo fuera de rango."""

    codigo = "aviso_invalido"
