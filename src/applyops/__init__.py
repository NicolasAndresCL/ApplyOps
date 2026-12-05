"""ApplyOps: búsqueda de trabajo continua y dirigida, y embudo para vender servicios.

Recolecta ofertas de fuentes con API pública, las puntúa contra el perfil,
adapta CV y carta y lleva el seguimiento. Desde la 0.5.0 lleva también el
embudo comercial del módulo Servicios, y desde la 0.7.0 el seguimiento
de postulaciones; desde la 0.8.0, contratos de mantención, MRR y el panel
de Servicios; desde la 0.9.0, CV y carta adaptados a cada postulación (solo
con hechos del perfil, en PDF); desde la 0.10.0 y la 0.11.0, más fuentes de
oportunidades y de ofertas; desde la 0.12.0, lo necesario para exponer la API
(token, límites, métricas, resumen diario que lee n8n); desde la 0.14.0, la imagen
publicada por tag en GHCR y el puntaje de licitaciones que mira el título. Ninguna parte
del sistema postula ni contacta a nadie: el clic final siempre lo da una persona.

`__version__` es una de las fuentes de la versión; `tests/test_version.py`
verifica que coincida con pyproject, README, CHANGELOG y la imagen de Kubernetes.

Refactor: Nicolás Cano Leal / Fecha: 2026-12-05
"""

__version__ = "0.14.1"
