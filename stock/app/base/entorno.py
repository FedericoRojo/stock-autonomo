"""entorno.py — el .env de stock, las rutas y la URL de la base. Nada más.

Es lo que `config.py` era antes de que existiera la base, menos el puente al
pipeline. La separación existe por una razón concreta: `app/base/db.py` necesita
`DATABASE_URL`, y mientras eso viviera en `config.py` —que termina con
`from llm.pipeline import ...`— cualquier cosa que abriera una conexión
cargaba también pandas, el pipeline entero y exigía el editable install de
`tesis-facturas`. `scripts.db reset`, el seed del catálogo y el banco de
resolución no llaman al modelo nunca, y no tienen por qué poder llamarlo.

La regla: **este módulo no importa nada del proyecto ni crea directorios.**
Importarlo es leer un archivo de texto y armar unas rutas. Los `mkdir` van en
quien escribe (`subidas.py`), y el puente a `llm` sigue en `config.py`, que es
el único que lo necesita.

Las rutas se resuelven contra la carpeta del repo y no contra el cwd:
`uvicorn app.main:app` o `python -m scripts.db` corridos desde otro lado tienen
que escribir en el mismo `data/`.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["RAIZ", "DIR_DATOS", "DIR_SUBIDAS", "DIR_FACTURAS", "CORS_ORIGENES",
           "TOPE_BYTES", "DATABASE_URL"]

RAIZ = Path(__file__).resolve().parents[2]   # app/base/ → stock/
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

# Los tres directorios de `data/` son tres cosas distintas, y por eso son tres:
#
#   subidas/   lo que mandó el cliente. Entrada.
#   llm/       lo que contestó el modelo, crudo. El caché de la tesis. Lo fija
#              `config.py` vía DIR_CACHE_LLM, porque es asunto del pipeline.
#   facturas/  el `doc` fusionado. La salida del pipeline, que es lo que sirve
#              la API.
#
# El `doc` va aparte de `llm/` a propósito. `extraccion.py` guarda el texto
# crudo y NO el parseado, porque el parseo es lo que se itera y guardar su
# salida congelaría el bug en vez del dato. Lo de `facturas/` es otro artefacto
# con otro ciclo de vida —lo que la app le mostró al usuario y lo que va a
# confirmar—, y ése sí tiene que quedar fijo aunque el parser cambie.
DIR_FACTURAS = DIR_DATOS / "facturas"

# Los orígenes del frontend. Vacío = no se monta el middleware, que es lo que
# corresponde si el frontend termina servido por este mismo FastAPI.
CORS_ORIGENES = [o.strip() for o in
                 os.environ.get("CORS_ORIGENES", "").split(",") if o.strip()]

# Tope por hoja. Una foto de factura de un celular actual anda por los 2-5 MB.
TOPE_BYTES = int(os.environ.get("TOPE_BYTES", 15 * 1024 * 1024))

# La base. La ÚNICA variable sin default, y es la diferencia entre las rutas y
# esto: si `DIR_DATOS` cae al default, los archivos van a parar a `data/` del
# repo y ahí están, visibles. Una URL de base inventada por defecto —el típico
# `localhost/postgres`— te conecta a una base que no es la tuya y el error
# aparece recién cuando una query no encuentra una tabla.
#
# Vacía y no ausente: quien la necesita es `app/base/db.py`, y prefiere fallar al
# abrir la conexión, con un mensaje que nombra el `.env`, antes que acá y
# tumbando el import de un módulo que también sirve para otras cosas.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
