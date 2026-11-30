"""config.py — el puente al pipeline. Sólo lo que hace falta para PROCESAR.

**Es el único módulo que importa `llm`**, y no por prolijidad: el import tiene
que pasar después de que el entorno esté armado, y tener un solo lugar donde eso
ocurre es lo que hace que ese orden no dependa de en qué archivo estés parado.

`llm/extraccion.py` lee el entorno en el cuerpo del módulo, no adentro de una
función:

    MODELO_FACTURA = os.environ.get("MODELO_FACTURA", "moonshotai/kimi-k3")
    DIR_CACHE = Path(os.environ.get("DIR_CACHE_LLM", "data/llm"))

O sea que para cuando `from llm.pipeline import ...` termina, esas constantes ya
están fijadas y setear la variable después no cambia nada. Si `DIR_CACHE_LLM`
llegara tarde, el caché caería en `data/llm` **relativo al directorio desde el
que arrancaste uvicorn**, que es una carpeta distinta según desde dónde lo
corriste. Por eso el import de `llm` está al final del archivo y no arriba.

El `.env`, las rutas y `DATABASE_URL` viven en `entorno.py`, que no importa
nada. Lo que se separó es esto: la lectura de una factura ya procesada, la
base, el seed y el banco no pasan por acá y no cargan el pipeline. Sólo
`main.py` importa este módulo, porque sólo el POST procesa.
"""

from __future__ import annotations

import os

from ..base.entorno import DIR_DATOS

__all__ = ["MODELO_FACTURA", "extraer_factura"]

# Tiene que estar ANTES del import de `llm`: ver el docstring de arriba.
# `setdefault` y no asignación directa, para que un `DIR_CACHE_LLM` exportado a
# mano en la terminal siga ganando, igual que en el otro repo.
os.environ.setdefault("DIR_CACHE_LLM", str(DIR_DATOS / "llm"))

# `MODELO_FACTURA` viaja para dejar anotado en el `doc` guardado con qué se
# extrajo: sin eso, un `data/facturas/` de hace dos semanas no dice a qué
# modelo corresponde, que es el mismo problema que el sobre resuelve para el
# caché.
from llm.pipeline import MODELO_FACTURA, extraer_factura  # noqa: E402
