"""api.py — lo único que sabe cómo se le habla a un LLM. Lo comparten los dos pipelines.

Vive en la raíz y no adentro de `nucleo/` a propósito: `nucleo/` es el contrato y
la medición, y su propiedad más útil es que no importa ni `paddleocr` ni `openai`,
así que el paso 5 se prueba y se mide sin GPU y sin API key. Meter el cliente ahí
rompería eso. Acá arriba, en cambio, `ocr/` y `llm/` lo pueden usar los dos sin
importarse entre sí, que es la regla que mantiene separados a los pipelines.

`openai` se importa adentro de `get_client`, no acá arriba: `import api` no
arrastra la dependencia, y `extraer_json` —que es stdlib puro— se puede usar en
una máquina que no la tenga instalada.

    from api import get_client, data_url, extraer_json

**Otros proveedores** (29/10/2026). Un modelo con prefijo va a otra API:
`deepseek:` a DeepSeek con `DEEPSEEK_API_KEY`, `nanogpt:` a NanoGPT con
`NANO_GPT_API_KEY`; sin prefijo, a NVIDIA. `proveedor()` parte el nombre y
`get_client(nombre)` da el cliente. `get_client()` sin argumentos sigue siendo
NVIDIA: lo usan así `ocr/` y stock, y no cambian.

NanoGPT es un intermediario: reparte cada modelo entre los proveedores que lo
sirven. Sin elegir uno, cobra el precio de lista del modelo; los que no tienen
proveedores para elegir (`kimi-k3.1-pro`, hoy) sólo se pueden pedir así.

`deepseek-flash` es un alias que DeepSeek mueve a cada versión nueva, así que la
versión va escrita a mano después de una `@` (`deepseek:deepseek-flash@1017`):
queda en el nombre del caché y en el sobre, y a la API le llega sin ella. Nadie
la verifica: cuando el changelog anuncia otra versión, se cambia el sufijo.
"""

from __future__ import annotations

import base64
import functools
import json
import mimetypes
import os
import re
from pathlib import Path

__all__ = ["BASE_URL", "RUTA_ENV", "cargar_env", "PROVEEDORES", "proveedor",
           "get_client", "data_url", "extraer_json"]

BASE_URL = "https://integrate.api.nvidia.com/v1"
# prefijo del modelo → (URL de la API, variable de la key)
PROVEEDORES = {"deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
               "nanogpt": ("https://nano-gpt.com/api/v1", "NANO_GPT_API_KEY")}


# --------------------------------------------------------------------------
# El .env
# --------------------------------------------------------------------------

RUTA_ENV = Path(__file__).with_name(".env")


def cargar_env(ruta: Path = RUTA_ENV) -> None:
    """Vuelca un `.env` de la raíz en `os.environ`, sin pisar lo ya seteado.

    Es un parser stdlib de cuatro líneas y no `python-dotenv` a propósito: la
    dependencia habría que agregarla a las tres listas de requirements, incluida
    la base, que hoy corre el paso 5 sin `openai` y sin API key. Pagar eso por
    partir `CLAVE=valor` no cierra.

    Que no pise es lo que hace útil al archivo: el `.env` es el default de la
    máquina, y `$env:MODELO_FACTURA = ...` en una terminal es el experimento de
    hoy. El experimento tiene que ganar.
    """
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        os.environ.setdefault(clave.strip(), valor.strip().strip("\"'"))


# Se carga al importar `api`, que es lo primero que importan los dos pipelines.
# Tiene que ser antes que ellos porque `llm/extraccion.py` lee `os.environ` en el
# cuerpo del módulo —`MODELO_FACTURA`, `DIR_CACHE_LLM`— y no adentro de una
# función: si el .env llegara después, esas constantes ya estarían fijadas.
cargar_env()


# --------------------------------------------------------------------------
# El cliente
# --------------------------------------------------------------------------

def _api_key() -> str:
    """Busca la key en variable de entorno y, si no, en los secrets de Colab."""
    key = os.environ.get("NVIDIA_API_KEY")
    if key:
        return key
    try:
        from google.colab import userdata  # type: ignore

        return userdata.get("NVIDIA_API_KEY")
    except Exception as e:  # pragma: no cover
        raise RuntimeError(
            f"No encontré NVIDIA_API_KEY. Local: ponela en {RUTA_ENV} como "
            f"`NVIDIA_API_KEY=nvapi-...` o exportala como variable de entorno. "
            f"En Colab, en los secrets (ícono de la llave)."
        ) from e


def proveedor(modelo: str) -> tuple[str, str]:
    """`deepseek:x@1017` → `("deepseek", "x")`; sin prefijo → `("nvidia", modelo)`.

    La `@versión` es sólo para el nombre del caché: la API no la conoce.
    """
    modelo = modelo.partition("@")[0]
    prefijo, _, resto = modelo.partition(":")
    if prefijo in PROVEEDORES:
        return prefijo, resto
    return "nvidia", modelo


@functools.lru_cache(maxsize=None)
def get_client(nombre: str = "nvidia"):
    from openai import OpenAI

    if nombre in PROVEEDORES:
        url, variable = PROVEEDORES[nombre]
        clave = os.environ.get(variable)
        if not clave:
            raise RuntimeError(f"No encontré {variable}. Ponela en {RUTA_ENV} "
                               f"como `{variable}=...`.")
        return OpenAI(base_url=url, api_key=clave)
    return OpenAI(base_url=BASE_URL, api_key=_api_key())


# --------------------------------------------------------------------------
# Lo que se le manda y lo que devuelve
# --------------------------------------------------------------------------

def data_url(ruta: str | Path) -> str:
    """Imagen en disco → `data:` URL en base64, que es como viaja en el mensaje."""
    ruta = Path(ruta)
    mime = mimetypes.guess_type(str(ruta))[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(ruta.read_bytes()).decode()}"


def extraer_json(raw: str, etiqueta: str = "llm", verbose: bool = True) -> dict | None:
    """Respuesta cruda del modelo → dict, aguantando ruido alrededor.

    Los modelos chicos envuelven el JSON en ```json, lo prologan con una frase o
    le agregan una explicación después. Pedirlo "sin markdown" en el prompt ayuda
    pero no alcanza, así que se busca el primer objeto que aparezca en el texto.

    Devuelve None —nunca lanza— cuando no hay JSON o no parsea: quien llama decide
    si eso es un reintento, un vacío o un error. `etiqueta` es sólo el prefijo de
    los mensajes, para saber cuál de las llamadas falló.
    """
    texto = raw.replace("```json", "").replace("```", "").strip()
    m = re.search(r"\{.*\}", texto, re.S)     # el primer objeto JSON que aparezca
    if not m:
        if verbose:
            print(f"[{etiqueta}] no hay JSON en la respuesta: {texto[:200]}")
        return None
    try:
        return json.loads(m.group())
    except json.JSONDecodeError as e:
        if verbose:
            print(f"[{etiqueta}] JSON inválido ({e}): {m.group()[:200]}")
        return None
