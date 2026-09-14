"""esquema.py — el formato canónico de una factura. Sólo la forma, no cómo se llena.

El problema que resuelve
------------------------
Los .json de `imagenes/` se cargaron a mano, uno por uno, y cada uno usa sus
propios nombres para las mismas cosas:

    factura1  items[].producto     items[].neto_total
    factura2  items[].descripcion  items[].importe      (y el código en `articulo`)
    factura4  items[].descripcion  items[].importe
    factura5  items[].descripcion  items[].total
    factura6  items[].descripcion  items[].importe

Así no se puede medir nada: cualquier comparación campo a campo estaría
midiendo la variación de quien cargó el JSON, no la del pipeline. Este módulo
define UN esquema canónico, y las dos puntas se traducen a él:

    el ground truth        → ground_truth.desde_ground_truth
    la salida del pipeline → items.desde_filas / items.estandarizar

y recién entonces la comparación (`evaluacion.comparar_items`) es posible.

Por qué sólo `items` y `totales`
--------------------------------
`items` es el producto: es lo que se va a cargar al sistema, y es lo único que
el pipeline geométrico extrae. Las cabeceras —emisor, cliente, CAE, número de
comprobante— estuvieron en el esquema mientras el ground truth las traía, pero
ningún módulo las llenaba ni las leía: eran peso muerto que inflaba el informe
de campos vacíos con filas que nunca iban a completarse.

`totales` no es un producto: es un verificador. Sirve para una sola pregunta,
que se contesta sin comparar contra nada:

    total = (suma_de_items - descuento) + iva + percepciones

y para el flag `iva_incluido`, que dice si los precios de los items ya traen el
IVA adentro. Ese flag es lo que va a evitar el falso positivo cuando se cruce
este pipeline con el pipeline LLM: si uno de los dos lee precios con IVA y el
otro sin, la diferencia va a ser de 21% y no va a ser un error de lectura.

Acá no hay lógica de traducción ni de geometría: sólo el molde, los nombres de
los campos y las dos formas de sacar un documento canónico del programa (a un
DataFrame para mirarlo, a un .json para diffearlo). Es el módulo que importan
todos los demás y que no importa a ninguno.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

__all__ = [
    "ESQUEMA", "CAMPOS_ITEM", "CAMPOS_ESENCIALES",
    "CAMPOS_NUMERICOS", "ITEM_NUMERICOS",
    "documento_vacio", "items_a_dataframe", "guardar_doc",
]

# `neto` es la base gravada: la suma de los items YA descontado el descuento
# global. Guardarla así —y no la suma bruta, que sale de los items mismos— es
# lo que hace que la identidad de verificación cierre en una sola línea.
ESQUEMA = {
    "totales": ["neto", "descuento", "iva", "percepciones", "total",
                "iva_incluido"],
}

CAMPOS_ITEM = ["codigo", "descripcion", "cantidad", "unidad", "precio_unitario",
               "descuento_pct", "importe", "codigo_barras", "codigo_proveedor"]

# Los cinco que se miden. Un item sin `unidad` sigue siendo un item; uno sin
# `importe` no sirve para nada. `items.estandarizar` decide con este conjunto
# si le pide ayuda al LLM, y `evaluacion.comparar_items` reporta sobre él.
CAMPOS_ESENCIALES = ("codigo", "descripcion", "cantidad", "precio_unitario",
                     "importe")

# Campos que son numéricos: se pasan por `valores.a_numero` al normalizar.
# `iva_incluido` queda afuera a propósito: es un booleano, no un importe.
CAMPOS_NUMERICOS = {
    ("totales", "neto"), ("totales", "descuento"), ("totales", "iva"),
    ("totales", "percepciones"), ("totales", "total"),
}
ITEM_NUMERICOS = {"cantidad", "precio_unitario", "descuento_pct", "importe"}


def documento_vacio() -> dict:
    """Estructura canónica con todos los campos en None. Es el molde."""
    doc = {sec: {campo: None for campo in campos} for sec, campos in ESQUEMA.items()}
    doc["items"] = []
    return doc


def items_a_dataframe(doc: dict) -> pd.DataFrame:
    """Los items canónicos como tabla — la forma en que se van a comparar."""
    return pd.DataFrame(doc["items"], columns=CAMPOS_ITEM)


def guardar_doc(doc: dict, ruta: str | Path) -> Path:
    """El documento canónico a un .json, para poder mirarlo y diffearlo.

    Hasta acá la salida del paso 5 vivía sólo en memoria: `banco.py` la medía,
    imprimía el resumen y la tiraba. Eso alcanza para saber QUÉ porcentaje sale
    bien, pero no para ver qué cambió entre dos versiones del código sin volver
    a correr todo — y el OCR es la parte cara.

    Se guarda en la forma canónica y no en la del ground truth original: la
    comparación que vale es contra el `desde_ground_truth` ya normalizado, que
    es la única que no mide la variación de quien cargó el JSON a mano.
    """
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return ruta
