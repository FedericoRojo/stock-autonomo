"""config.py — el .env de stock, las rutas, y el puente al pipeline.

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

Las rutas se resuelven contra la carpeta del repo y no contra el cwd, por lo
mismo: `uvicorn app.main:app` corrido desde otro lado tiene que escribir en el
mismo `data/`.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["RAIZ", "DIR_DATOS", "DIR_SUBIDAS", "CORS_ORIGENES", "TOPE_BYTES",
           "extraer_factura"]

RAIZ = Path(__file__).resolve().parent.parent
RUTA_ENV = RAIZ / ".env"


def _volcar_env(ruta: Path) -> None:
    """Vuelca un `.env` en `os.environ` sin pisar lo ya seteado.

    Es casi el mismo parser que `api.cargar_env`, y está duplicado a propósito:
    `api` corre su versión sobre `tesis-facturas/.env` **al importarse**, así que
    cualquier forma de reusarlo implicaría importar `api` primero, y entonces el
    `.env` del otro repo ganaría sobre éste por ser el que llegó antes. Seis
    líneas es el precio de que el `.env` de stock sea el que manda.
    """
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))


_volcar_env(RUTA_ENV)


def _ruta(variable: str, default: str) -> Path:
    """Una ruta del entorno, siempre absoluta y anclada al repo si es relativa."""
    ruta = Path(os.environ.get(variable, default))
    return ruta if ruta.is_absolute() else RAIZ / ruta


DIR_DATOS = _ruta("DIR_DATOS", "data")
DIR_SUBIDAS = DIR_DATOS / "subidas"

# Tiene que estar ANTES del import de `llm`: ver el docstring de arriba.
# `setdefault` y no asignación directa, para que un `DIR_CACHE_LLM` exportado a
# mano en la terminal siga ganando, igual que en el otro repo.
os.environ.setdefault("DIR_CACHE_LLM", str(DIR_DATOS / "llm"))

DIR_SUBIDAS.mkdir(parents=True, exist_ok=True)

# Los orígenes del frontend. Vacío = no se monta el middleware, que es lo que
# corresponde si el frontend termina servido por este mismo FastAPI.
CORS_ORIGENES = [o.strip() for o in
                 os.environ.get("CORS_ORIGENES", "").split(",") if o.strip()]

# Tope por hoja. Una foto de factura de un celular actual anda por los 2-5 MB.
TOPE_BYTES = int(os.environ.get("TOPE_BYTES", 15 * 1024 * 1024))

from llm.pipeline import extraer_factura  # noqa: E402  (ver el docstring)
