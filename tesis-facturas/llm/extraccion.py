"""extraccion.py — imagen → LLM → documento canónico. Lo único que llama a la API.

Tiene la misma forma que `ocr/paddle.py`, y por la misma razón: una función que
paga lo caro y **guarda la respuesta cruda**, y otra que la levanta de disco.

    pedir_factura("factura2.jpeg")     # llama, cobra, guarda en data/llm/
    cargar_respuesta("factura2")       # gratis, y siempre lo mismo

En el pipeline A lo caro era el OCR (lento, con GPU). Acá lo caro es la llamada:
cuesta plata, tarda, y **no es determinista**. Ese último punto es el que obliga
a cachear y no sólo lo recomienda: sin la respuesta guardada, dos corridas del
mismo código sobre la misma factura pueden dar distinto, y entonces no se puede
decir si un cambio mejoró algo o si el modelo tuvo un buen día. Con el caché,
iterar el parseo y la evaluación cuesta cero llamadas y la medición es repetible.

Se guarda el texto crudo del modelo y no el `doc` ya parseado, a propósito: el
parseo es justamente lo que se está iterando, y guardar su salida congelaría el
bug en vez del dato.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from api import data_url, extraer_json, get_client, proveedor
from nucleo.esquema import (CAMPOS_ITEM, ESQUEMA, ITEM_NUMERICOS,
                            documento_vacio)
from nucleo.valores import a_numero, a_texto

from .prompt import PROMPT_FACTURA, FacturaLLM

__all__ = ["MODELO_FACTURA", "DIR_CACHE", "RespuestaVacia", "pedir_factura",
           "cargar_respuesta", "a_documento", "hoja_declarada", "sobre_de",
           "extraer"]

# Por NanoGPT desde el 29/10/2026: `moonshotai/kimi-k3` de NVIDIA dejó de andar.
MODELO_FACTURA = os.environ.get(
    "MODELO_FACTURA", "nanogpt:moonshotai/kimi-k3.1-pro")

# Adentro del repo pero ignorada por git (`data/*` en .gitignore): son datos de
# facturas reales, igual que el ground truth.
DIR_CACHE = Path(os.environ.get("DIR_CACHE_LLM", "data/llm"))

# El tope de salida de cada proveedor. DeepSeek razona por defecto, y lo dejamos
# así: el razonamiento sale del mismo `max_tokens`, y con 4096 —la hoja 1 de
# `factura2` sola ya gasta ~3650 de JSON— cortaría la respuesta y se perdería la
# factura entera. Con razonamiento, además, ignora `temperature`. Por NanoGPT,
# Kimi K3.1 Pro razona siempre: mismo tope.
MAX_TOKENS = {"nvidia": 4096, "deepseek": 32768, "nanogpt": 32768}


class RespuestaVacia(Exception):
    """El modelo contestó sin texto. No se cachea: reintentar puede andar."""


def _slug(modelo: str) -> str:
    """`nvidia/nemotron-3-nano` → `nvidia-nemotron-3-nano`, para usarlo de nombre."""
    return modelo.replace("/", "-").replace(":", "-").replace("@", "-")


def ruta_cache(nombre: str, modelo: str = MODELO_FACTURA) -> Path:
    """Dónde vive la respuesta cruda de una factura para un modelo dado.

    El modelo va en el nombre del archivo y no en una subcarpeta porque comparar
    dos modelos sobre el mismo corpus es el experimento central del pipeline B:
    tenerlos uno al lado del otro hace obvio qué se corrió.
    """
    return DIR_CACHE / f"{nombre}_{_slug(modelo)}.json"


# --------------------------------------------------------------------------
# La llamada y su caché
# --------------------------------------------------------------------------

def pedir_factura(ruta: str | Path, modelo: str = MODELO_FACTURA,
                  guardar: bool = True, verbose: bool = True) -> dict:
    """Imagen → una llamada al LLM. Devuelve el sobre con la respuesta cruda.

    El sobre guarda con qué se corrió (modelo, prompt, fecha) además de qué
    contestó. Sin eso, un `data/llm/` de hace dos semanas es un texto suelto que
    no se sabe a qué prompt corresponde, y el caché deja de servir para comparar.
    """
    ruta = Path(ruta)
    nombre_proveedor, modelo_api = proveedor(modelo)
    rta = get_client(nombre_proveedor).chat.completions.create(
        model=modelo_api,
        messages=[
            {"role": "system", "content": PROMPT_FACTURA},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": data_url(ruta)}}
            ]},
        ],
        max_tokens=MAX_TOKENS[nombre_proveedor],
        temperature=0.0,
    )
    eleccion = rta.choices[0]
    sobre = {
        "factura": ruta.stem,
        "modelo": modelo,
        "prompt": PROMPT_FACTURA,
        "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "respuesta": eleccion.message.content,
        "fin": eleccion.finish_reason,
    }
    uso = getattr(rta, "usage", None)
    if uso is not None:
        sobre["tokens"] = {"entrada": uso.prompt_tokens,
                           "salida": uso.completion_tokens}

    # Una respuesta vacía no es "una factura sin items": es que la llamada no
    # sirvió. Ya pasó con kimi-k3 —`content` en None con 32 tokens de salida,
    # sobre una foto que el mismo modelo leía bien— y guardarla envenenaba el
    # caché: cada lectura posterior de esa imagen reusaba el vacío.
    if not sobre["respuesta"]:
        salida = sobre.get("tokens", {}).get("salida")
        raise RespuestaVacia(
            f"el modelo {modelo} devolvió una respuesta vacía para {ruta.name} "
            f"(finish_reason={sobre['fin']}, {salida} tokens de salida). "
            f"Suele ser algo pasajero del proveedor: probá de nuevo.")

    if guardar:
        destino = ruta_cache(ruta.stem, modelo)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(sobre, ensure_ascii=False, indent=2),
                           encoding="utf-8")
        if verbose:
            print(f"[extraccion] respuesta guardada en {destino}")
    return sobre


def cargar_respuesta(nombre: str, modelo: str = MODELO_FACTURA) -> dict:
    """Levanta un sobre guardado por `pedir_factura`. El equivalente de `cargar_ocr_json`."""
    ruta = ruta_cache(nombre, modelo)
    if not ruta.exists():
        raise FileNotFoundError(
            f"no hay respuesta cacheada en {ruta}. Corré "
            f"`pedir_factura` sobre la imagen de {nombre} primero.")
    sobre = json.loads(ruta.read_text(encoding="utf-8"))
    if "respuesta" not in sobre:
        raise ValueError(f"{ruta} no parece un sobre de `pedir_factura`")
    return sobre


# --------------------------------------------------------------------------
# Respuesta cruda → documento canónico
# --------------------------------------------------------------------------

def _parsear(sobre: dict, verbose: bool = True) -> tuple[FacturaLLM | None, list[str]]:
    """Sobre → `FacturaLLM` validada, o None y el aviso de por qué no.

    Está separado de `a_documento` porque `hoja_declarada` necesita lo mismo y
    duplicar el parseo sería tener dos lugares donde arreglar el día que el
    modelo invente una forma nueva de envolver el JSON.
    """
    crudo = extraer_json(sobre["respuesta"], etiqueta="factura-llm", verbose=verbose)
    if crudo is None:
        return None, ["la respuesta del modelo no traía JSON parseable"]
    try:
        return FacturaLLM.model_validate(crudo), []
    except Exception as e:
        return None, [f"la respuesta no valida contra el esquema: {e}"]


def hoja_declarada(sobre: dict, verbose: bool = False) -> tuple[int | None, int | None]:
    """Qué dice la hoja de sí misma: `(hoja, de_hojas)` del 'Hoja: N de M' impreso.

    No sale del `doc` porque no es contenido de la factura sino metadata de la
    imagen — meterla en el contrato obligaría a `ocr/` a producirla para seguir
    siendo comparable. La usa `pipeline.fusionar_sobres` para avisar si falta
    una hoja o si vienen desordenadas, y después la tira.

    Devuelve `(None, None)` si el sobre no parsea: quien llama ya se va a enterar
    por los avisos de `a_documento`, y un chequeo de orden no es motivo para
    romper una corrida.
    """
    factura, _ = _parsear(sobre, verbose=verbose)
    if factura is None:
        return None, None
    return factura.hoja, factura.de_hojas


def a_documento(sobre: dict, verbose: bool = True) -> tuple[dict, list[str]]:
    """Sobre → `doc` canónico + avisos. No llama a la API: corre sobre el caché.

    Devuelve avisos en vez de lanzar, igual que `items.estandarizar`: una factura
    que el modelo leyó a medias sigue siendo medible, y el aviso es el que dice
    por qué el número bajó.

    `hoja` y `de_hojas` de la respuesta se ignoran acá a propósito: no son parte
    del contrato. Se leen con `hoja_declarada`.
    """
    doc = documento_vacio()

    factura, avisos = _parsear(sobre, verbose=verbose)
    if factura is None:
        return doc, avisos

    # Se vuelve a pasar por `a_numero`/`a_texto` aunque pydantic ya haya tipado:
    # el modelo devuelve strings como "1.234,56" cada tantas llamadas, y ésa es
    # exactamente la normalización que el pipeline A ya tiene medida.
    for crudo_item in factura.items:
        item = {}
        for campo in CAMPOS_ITEM:
            valor = getattr(crudo_item, campo, None)
            item[campo] = (a_numero(valor) if campo in ITEM_NUMERICOS
                           else a_texto(valor))
        if any(item[c] is not None for c in CAMPOS_ITEM):
            doc["items"].append(item)

    for campo in ESQUEMA["totales"]:
        valor = getattr(factura.totales, campo, None)
        doc["totales"][campo] = (valor if campo == "iva_incluido"
                                 else a_numero(valor))

    if not doc["items"]:
        avisos.append("el modelo no devolvió ningún item")
    if doc["totales"]["iva_incluido"] is None:
        avisos.append("sin `iva_incluido`: la comparación contra el otro "
                      "pipeline puede dar 21% de diferencia y no ser un error")
    return doc, avisos


def sobre_de(ruta: str | Path, modelo: str = MODELO_FACTURA,
             usar_cache: bool = True, verbose: bool = True) -> dict:
    """La respuesta cruda de UNA imagen: del caché si está, de la API si no.

    Existe aparte de `extraer` porque el camino de varias hojas
    (`pipeline.extraer_factura`) necesita los sobres, no los `doc`: la
    numeración de hoja se lee del sobre y la fusión pasa después. Sin esto, esa
    decisión de caché estaría escrita dos veces.
    """
    ruta = Path(ruta)
    destino = ruta_cache(ruta.stem, modelo)
    if usar_cache and destino.exists():
        if verbose:
            print(f"[extraccion] usando el caché de {destino}")
        return cargar_respuesta(ruta.stem, modelo)
    return pedir_factura(ruta, modelo, verbose=verbose)


def extraer(ruta: str | Path, modelo: str = MODELO_FACTURA,
            usar_cache: bool = True, verbose: bool = True) -> tuple[dict, list[str]]:
    """Imagen → `doc` canónico, reusando el caché si ya está.

    Es el atajo de todos los días, para UNA imagen. Una factura repartida en
    varias hojas entra por `pipeline.extraer_factura`.

    `usar_cache=False` fuerza la llamada, que es lo que hay que hacer después de
    tocar el prompt: el sobre viejo corresponde al prompt viejo.
    """
    return a_documento(sobre_de(ruta, modelo, usar_cache, verbose), verbose=verbose)
