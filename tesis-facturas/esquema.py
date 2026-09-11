"""esquema.py — el formato canónico de una factura. Sólo la forma, no cómo se llena.

El problema que resuelve
------------------------
Los seis .json de `imagenes/` se cargaron a mano, uno por uno, y cada uno usa
sus propios nombres y su propia jerarquía para las mismas cosas:

    factura1  comprobante.numero = "0012-00004186"   items[].producto
    factura2  documento.numero   = "00077735"        items[].descripcion
    factura3  numero             = "00432864"        detalle[]
    factura4  comprobante.numero = "00024579"        items[].descripcion
    factura5  comprobante.numero = "0005-00011132"   items[].descripcion
    factura6  factura.numero     = "00386066"        items[].descripcion

Así no se puede medir nada: cualquier comparación campo a campo estaría
midiendo la variación de quien cargó el JSON, no la del pipeline. Este módulo
define UN esquema canónico, y las dos puntas se traducen a él:

    el ground truth        → ground_truth.desde_ground_truth
    la salida del pipeline → items.desde_filas / items.estandarizar

y recién entonces la comparación (`evaluacion.comparar_items`) es posible.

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

ESQUEMA = {
    "comprobante": ["clase", "letra", "codigo", "punto_venta", "numero",
                    "fecha", "hora", "hoja"],
    "emisor": ["razon_social", "nombre_fantasia", "domicilio", "localidad",
               "cuit", "iibb", "condicion_iva", "inicio_actividades",
               "telefono", "email", "fax", "web", "codigo_postal"],
    "cliente": ["nombre", "domicilio", "localidad", "cuit", "codigo",
                "condicion_iva", "condicion_venta"],
    "totales": ["neto", "descuento", "subtotal", "iva", "iva_10_5", "iva_pct",
                "percepciones", "total"],
    "cae": ["numero", "vencimiento"],
    "otros": ["vendedor", "codigo_barras", "observaciones", "total_en_letras"],
}

CAMPOS_ITEM = ["codigo", "descripcion", "cantidad", "unidad", "precio_unitario",
               "descuento_pct", "importe", "codigo_barras", "codigo_proveedor"]

# Los cinco que se miden. Un item sin `unidad` sigue siendo un item; uno sin
# `importe` no sirve para nada. `items.estandarizar` decide con este conjunto
# si le pide ayuda al LLM, y `evaluacion.comparar_items` reporta sobre él.
CAMPOS_ESENCIALES = ("codigo", "descripcion", "cantidad", "precio_unitario",
                     "importe")

# Campos que son numéricos: se pasan por `valores.a_numero` al normalizar.
CAMPOS_NUMERICOS = {
    ("totales", "neto"), ("totales", "descuento"), ("totales", "subtotal"),
    ("totales", "iva"), ("totales", "iva_10_5"), ("totales", "iva_pct"),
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
