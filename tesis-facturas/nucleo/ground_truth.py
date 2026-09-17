"""ground_truth.py — los .json cargados a mano → el esquema canónico.

Este módulo mira sólo hacia el corpus: lee los `.json` que se cargaron a mano y
los traduce al molde de `esquema.py`. No sabe que existe un pipeline, no importa
numpy y no toca una coordenada. Se podría borrar el pipeline entero y esto
seguiría teniendo sentido.

Tres decisiones de diseño que conviene tener presentes:

1. Sólo se traducen `items` y `totales`. Los .json traían también emisor,
   cliente, CAE y número de comprobante, y este módulo los mapeaba a un esquema
   que ningún otro módulo llenaba ni leía. Ver el encabezado de `esquema.py`:
   `items` es el producto, `totales` es el verificador, el resto era peso muerto.

2. La traducción es explícita, por tabla de alias. No se adivina por parecido.
   Si un campo del ground truth no tiene alias, NO se pierde en silencio:
   aparece en `avisos["sin_mapear"]`. Un normalizador que descarta callado es
   peor que no tener normalizador.

3. El esquema guarda los valores lo más cerca posible de la fuente (sólo
   normaliza números, y de eso se ocupa `valores.py`). Comparar con tolerancia
   — mayúsculas, acentos, espacios — es trabajo de la capa de evaluación, no de
   esta.

Uso:

    from nucleo.ground_truth import desde_ground_truth, informe_normalizacion

    doc, avisos = desde_ground_truth("imagenes/factura2.json")
    print(informe_normalizacion("imagenes"))
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .esquema import (CAMPOS_ITEM, CAMPOS_NUMERICOS, ESQUEMA, ITEM_NUMERICOS,
                     documento_vacio)
from .texto import clave
from .valores import a_numero, a_texto

__all__ = [
    "ALIAS", "ALIAS_ITEM", "SECCIONES", "CLAVES_ITEMS", "EXCLUIDAS_ITEMS",
    "desde_ground_truth", "normalizar_carpeta", "informe_normalizacion",
    "detalle_sin_mapear",
]


# --------------------------------------------------------------------------
# Tablas de alias — la traducción, explícita
# --------------------------------------------------------------------------
# Orden importa: el primer alias presente gana. Ver el caso `importe` abajo.

ALIAS = {
    "totales": {
        # `neto` es la base gravada: la suma de los items ya descontado el
        # descuento global. En factura4 eso es `subtotal` (11.157,03) y no
        # `neto_gravado` (12.396,70, que es la suma bruta); por eso `subtotal`
        # va antes que los alias de la suma bruta.
        "neto": ["neto", "subtotal", "sub_total", "neto_gravado", "gravado"],
        "descuento": ["descuento"],
        "iva": ["iva", "iva_importe", "iva_monto", "iva_21"],
        "percepciones": ["percepciones", "percepcion_iibb",
                         "percepcion_ingresos_brutos", "percep_ing_brutos"],
        "total": ["total", "total_a_pagar"],
        # El flag que cruza los dos pipelines: si los precios de los items ya
        # traen el IVA adentro, la diferencia contra el otro pipeline va a ser
        # de 21% y no va a ser un error de lectura.
        "iva_incluido": ["iva_incluido"],
    },
}

ALIAS_ITEM = {
    "codigo": ["codigo", "articulo"],
    "descripcion": ["descripcion", "producto"],
    "cantidad": ["cantidad", "cant_remitente"],
    "unidad": ["unidad_medida", "unidad"],
    "precio_unitario": ["precio_unitario", "precio"],
    "descuento_pct": ["porcentaje_bonificacion", "porcentaje_descuento",
                      "descuento_porcentaje"],
    # OJO con el orden: en factura3 convivían `total` (900,00 — un cargo suelto)
    # y `total_final` (60.358,31 — el importe de la línea). En factura5 el
    # importe de la línea se llama `total` a secas. Poniendo `total_final`
    # antes que `total`, los dos casos caen bien.
    "importe": ["importe", "neto_total", "total_final", "total"],
    "codigo_barras": ["codigo_barras", "cod_barras"],
    "codigo_proveedor": ["cod_proveedor", "codigo_proveedor"],
}

# Dónde buscar el bloque de totales. Los alias viejos (`pie`, `total`) se
# conservan: el corpus está recortado, pero nada impide que el próximo .json
# que se cargue a mano use otro nombre para el mismo recuadro.
SECCIONES = {
    "totales": ["totales", "pie", "total"],
}
CLAVES_ITEMS = ["items", "detalle", "lineas", "productos"]


# --------------------------------------------------------------------------
# Traducción
# --------------------------------------------------------------------------

class _Fuente:
    """Envuelve el JSON crudo y anota qué claves se consumieron.

    Sin esto no hay forma de saber qué quedó afuera, y un campo que desaparece
    sin ruido es exactamente el tipo de error que después no se encuentra.
    """

    def __init__(self, raw: dict):
        self.raw = raw
        self.consumidas: set[str] = set()

    def buscar(self, d: dict, prefijo: str, alias: list[str]):
        """Primer alias presente en `d`. Devuelve (valor, ruta) o (None, None)."""
        indice = {clave(k): k for k in d}
        for a in alias:
            k = indice.get(clave(a))
            if k is None:
                continue
            ruta = f"{prefijo}.{k}" if prefijo else str(k)
            # Un campo presente pero vacío está reconocido igual: se marca como
            # consumido para que no aparezca como "sin mapear". El ground truth
            # dice que ahí no hay dato, no que el esquema no lo contempla.
            self.consumidas.add(ruta)
            if d[k] not in ("", [], {}, None):
                return d[k], ruta
        return None, None

    def hojas(self) -> set[str]:
        """Todas las rutas hoja del JSON, con las listas colapsadas a `[]`."""
        rutas: set[str] = set()

        def caminar(obj, pref=""):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    caminar(v, f"{pref}.{k}" if pref else str(k))
            elif isinstance(obj, list):
                for v in obj:
                    caminar(v, f"{pref}[]")
            else:
                rutas.add(pref)

        caminar(self.raw)
        return rutas


def _ubicar(fuente: _Fuente, alias_seccion: list[str]) -> tuple[str, dict]:
    """Devuelve (prefijo, dict) de la sección, o ("", raíz) si viene aplanada.

    Devolver la raíz como respaldo es seguro porque el mapeo posterior es por
    alias: sólo levanta las claves que reconoce.
    """
    indice = {clave(k): k for k in fuente.raw}
    for a in alias_seccion:
        k = indice.get(clave(a))
        if isinstance(fuente.raw.get(k), dict):
            return k, fuente.raw[k]
    return "", fuente.raw


def _a_bool(valor):
    """Un booleano tolerante con la forma en que lo escriba quien cargue el JSON.

    Devuelve None —y no False— cuando el dato no está: "la factura no dice si
    el IVA va incluido" y "la factura dice que no va incluido" son cosas
    distintas, y colapsarlas haría que el flag mienta con confianza justo en el
    caso en que hay que desconfiar.
    """
    if isinstance(valor, bool):
        return valor
    if valor is None:
        return None
    t = clave(valor)
    if t in ("true", "si", "s", "1", "incluido"):
        return True
    if t in ("false", "no", "n", "0"):
        return False
    return None


def _normalizar_valor(seccion: str, campo: str, valor):
    if campo == "iva_incluido":
        return _a_bool(valor)
    if (seccion, campo) in CAMPOS_NUMERICOS:
        return a_numero(valor)
    return a_texto(valor)


def _item(fuente: _Fuente, crudo: dict, prefijo: str) -> dict:
    it = {c: None for c in CAMPOS_ITEM}
    if not isinstance(crudo, dict):
        return it
    for campo, alias in ALIAS_ITEM.items():
        valor, _ = fuente.buscar(crudo, prefijo, alias)
        it[campo] = a_numero(valor) if campo in ITEM_NUMERICOS else a_texto(valor)
    return it


def desde_ground_truth(ruta: str | Path) -> tuple[dict, dict]:
    """JSON cargado a mano → documento canónico + avisos.

    `avisos` trae:
      sin_mapear  — rutas del JSON que ninguna tabla de alias reconoció
      vacios      — campos canónicos que quedaron en None
      items       — cantidad de líneas leídas
    """
    ruta = Path(ruta)
    raw = json.loads(ruta.read_text(encoding="utf-8"))
    fuente = _Fuente(raw)
    doc = documento_vacio()

    for seccion, campos in ALIAS.items():
        prefijo, origen = _ubicar(fuente, SECCIONES[seccion])
        for campo, alias in campos.items():
            valor, _ = fuente.buscar(origen, prefijo, alias)
            doc[seccion][campo] = _normalizar_valor(seccion, campo, valor)

    lista, ruta_items = fuente.buscar(raw, "", CLAVES_ITEMS)
    if isinstance(lista, list):
        doc["items"] = [_item(fuente, c, f"{ruta_items}[]") for c in lista]
        # Sacar el contenedor de la lista de consumidas: si queda, el prefijo
        # `items[]` tapa TODOS los campos de item no reconocidos y el informe
        # de "sin mapear" da cero falsamente (así se escondía `despacho` en
        # factura5). Se marcan como consumidos los campos, no el contenedor.
        fuente.consumidas.discard(ruta_items)

    sin_mapear = sorted(r for r in fuente.hojas()
                        if not any(r == c or r.startswith(c + ".") or
                                   r.startswith(c + "[]")
                                   for c in fuente.consumidas))
    vacios = [f"{s}.{c}" for s, campos in ESQUEMA.items()
              for c in campos if doc[s][c] is None]

    return doc, {"archivo": ruta.name, "items": len(doc["items"]),
                 "sin_mapear": sin_mapear, "vacios": vacios}


# --------------------------------------------------------------------------
# Informe sobre el corpus
# --------------------------------------------------------------------------

# factura3 quedaba fuera del banco de items: era un comprobante de transporte
# (remitente, remito de origen, aforo, flete), no una tabla de productos. Sus
# líneas no tenían código ni descripción de artículo, así que medir precisión de
# items sobre ella castigaba al pipeline por una tarea que no es la suya. Ya no
# está en el corpus; la exclusión se conserva para que volver a ponerla no
# cambie los números sin que nadie se entere.
EXCLUIDAS_ITEMS = {"factura3"}


def normalizar_carpeta(carpeta: str | Path = "imagenes",
                       excluir: set[str] | None = EXCLUIDAS_ITEMS
                       ) -> dict[str, tuple[dict, dict]]:
    """Normaliza los .json no vacíos de la carpeta.

    `excluir=None` incluye todo, para cuando querés mirar el corpus completo
    y no el banco de pruebas de items.
    """
    carpeta = Path(carpeta)
    excluir = excluir or set()
    salida = {}
    for j in sorted(carpeta.glob("*.json")):
        if j.stat().st_size == 0 or j.stem in excluir:
            continue
        salida[j.stem] = desde_ground_truth(j)
    return salida


def informe_normalizacion(carpeta: str | Path = "imagenes",
                          excluir: set[str] | None = EXCLUIDAS_ITEMS) -> pd.DataFrame:
    """Una fila por factura: qué se pudo mapear y qué quedó afuera."""
    filas = []
    for nombre, (doc, av) in normalizar_carpeta(carpeta, excluir).items():
        completos = sum(1 for s, cs in ESQUEMA.items() for c in cs
                        if doc[s][c] is not None)
        totales = sum(len(cs) for cs in ESQUEMA.values())
        item_ok = {c: sum(1 for it in doc["items"] if it[c] is not None)
                   for c in ("codigo", "descripcion", "cantidad",
                             "precio_unitario", "importe")}
        filas.append({
            "factura": nombre,
            "totales": f"{completos}/{totales}",
            "items": av["items"],
            **{f"it_{k}": v for k, v in item_ok.items()},
            "sin_mapear": len(av["sin_mapear"]),
        })
    return pd.DataFrame(filas)


def detalle_sin_mapear(carpeta: str | Path = "imagenes",
                       excluir: set[str] | None = None) -> pd.DataFrame:
    """Qué campos del ground truth no entraron al esquema, y en cuál factura."""
    filas = []
    for nombre, (_, av) in normalizar_carpeta(carpeta, excluir).items():
        for ruta in av["sin_mapear"]:
            filas.append({"factura": nombre, "campo": ruta})
    return pd.DataFrame(filas)
