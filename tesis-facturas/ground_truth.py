"""ground_truth.py — los .json cargados a mano → el esquema canónico.

Este módulo mira sólo hacia el corpus: lee los `.json` que se cargaron a mano y
los traduce al molde de `esquema.py`. No sabe que existe un pipeline, no importa
numpy y no toca una coordenada. Se podría borrar el pipeline entero y esto
seguiría teniendo sentido.

Dos decisiones de diseño que conviene tener presentes:

1. La traducción es explícita, por tabla de alias. No se adivina por parecido.
   Si un campo del ground truth no tiene alias, NO se pierde en silencio:
   aparece en `avisos["sin_mapear"]`. Un normalizador que descarta callado es
   peor que no tener normalizador.

2. El esquema guarda los valores lo más cerca posible de la fuente (sólo
   normaliza números, fechas y CUIT, y de eso se ocupa `valores.py`). Comparar
   con tolerancia — mayúsculas, acentos, espacios — es trabajo de la capa de
   evaluación, no de esta.

Uso:

    from ground_truth import desde_ground_truth, informe_normalizacion

    doc, avisos = desde_ground_truth("imagenes/factura2.json")
    print(informe_normalizacion("imagenes"))
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from esquema import (CAMPOS_ITEM, CAMPOS_NUMERICOS, ESQUEMA, ITEM_NUMERICOS,
                     documento_vacio)
from texto import clave
from valores import a_cuit, a_fecha, a_numero, a_texto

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
    "comprobante": {
        "clase": ["tipo_comprobante", "tipo_documento", "descripcion"],
        "letra": ["letra", "tipo"],
        "codigo": ["codigo", "cod_tipo", "codigo_tipo"],
        "punto_venta": ["punto_venta"],
        "numero": ["numero"],
        "fecha": ["fecha", "fecha_emision"],
        "hora": ["hora"],
        "hoja": ["hoja", "pagina"],
    },
    "emisor": {
        "razon_social": ["razon_social", "nombre", "empresa"],
        "nombre_fantasia": ["nombre_fantasia", "nombre_comercial", "titular"],
        "domicilio": ["domicilio", "direccion"],
        "localidad": ["localidad"],
        "cuit": ["cuit"],
        "iibb": ["iibb", "ingresos_brutos", "ingresos_brutos_cm", "iib_cm"],
        "condicion_iva": ["condicion_iva", "iva"],
        "inicio_actividades": ["inicio_actividades", "fecha_inicio_actividades"],
        "telefono": ["telefono", "telefono_fax"],
        "email": ["email"],
        "fax": ["fax"],
        "web": ["web", "sitio_web"],
        "codigo_postal": ["codigo_postal"],
    },
    "cliente": {
        "nombre": ["nombre", "razon_social"],
        "domicilio": ["domicilio", "domicilio_comercial", "direccion"],
        "localidad": ["localidad"],
        "cuit": ["cuit"],
        "codigo": ["codigo", "nro_cliente"],
        "condicion_iva": ["condicion_iva"],
        "condicion_venta": ["condicion_venta"],
    },
    "totales": {
        "neto": ["neto_gravado", "gravado", "neto"],
        "descuento": ["descuento"],
        "subtotal": ["subtotal", "sub_total"],
        "iva": ["iva_importe", "iva_monto", "iva", "iva_21"],
        "iva_10_5": ["iva_10_5"],
        "iva_pct": ["iva_porcentaje", "iva_pct"],
        "percepciones": ["percepcion_iibb", "percepcion_ingresos_brutos",
                         "percep_ing_brutos"],
        "total": ["total_a_pagar", "total"],
    },
    "cae": {
        "numero": ["numero", "cae"],
        "vencimiento": ["vencimiento", "fecha_vencimiento", "vencimiento_cae"],
    },
    "otros": {
        "vendedor": ["vendedor", "usuario"],
        "codigo_barras": ["codigo_barras"],
        "observaciones": ["observaciones", "condiciones", "leyenda", "notas"],
        "total_en_letras": ["total_en_letras"],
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
    # OJO con el orden: en factura3 conviven `total` (900,00 — un cargo suelto)
    # y `total_final` (60.358,31 — el importe de la línea). En factura5 el
    # importe de la línea se llama `total` a secas. Poniendo `total_final`
    # antes que `total`, los dos casos caen bien.
    "importe": ["importe", "neto_total", "total_final", "total"],
    "codigo_barras": ["codigo_barras", "cod_barras"],
    "codigo_proveedor": ["cod_proveedor", "codigo_proveedor"],
}

# Secciones del ground truth: dónde buscar cada bloque canónico.
SECCIONES = {
    "comprobante": ["comprobante", "factura", "documento"],
    "emisor": ["emisor", "empresa"],
    "cliente": ["cliente", "receptor", "destinatario"],
    "totales": ["totales", "pie", "total"],
    "cae": ["cae"],
    "otros": [],          # no tiene contenedor propio: se busca por todo el doc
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

    factura3 no anida el comprobante: tipo_documento, numero y fecha_emision
    cuelgan de la raíz. Devolver la raíz como fallback es seguro porque el
    mapeo posterior es por alias: sólo levanta las claves que reconoce.
    """
    indice = {clave(k): k for k in fuente.raw}
    for a in alias_seccion:
        k = indice.get(clave(a))
        if isinstance(fuente.raw.get(k), dict):
            return k, fuente.raw[k]
    return "", fuente.raw


def _normalizar_valor(seccion: str, campo: str, valor):
    if (seccion, campo) in CAMPOS_NUMERICOS:
        return a_numero(valor)
    if campo == "cuit":
        return a_cuit(valor)
    if campo in ("fecha", "vencimiento", "inicio_actividades"):
        return a_fecha(valor)
    return a_texto(valor)


_RE_LETRA = re.compile(r"^[A-Ma-m]$")


def _partir_numero(comp: dict) -> None:
    """'0012-00004186' → punto_venta '0012' + numero '00004186'.

    Facturas 1 y 5 traen el punto de venta pegado al número; las otras los
    traen separados. Sin esto, comparar `numero` entre formatos da siempre
    distinto aunque la lectura sea perfecta.
    """
    num = comp.get("numero")
    if not num or "-" not in num:
        return
    izq, _, der = num.rpartition("-")
    if izq.isdigit() and der.isdigit():
        comp["punto_venta"] = comp.get("punto_venta") or izq
        comp["numero"] = der


def _acomodar_tipo(comp: dict) -> None:
    """Separa la letra de la clase cuando vienen juntas o cruzadas.

    factura2: tipo_comprobante='FACTURA' + letra='A'   → clase / letra
    factura4: tipo_comprobante='FACTURA A'             → hay que partirlo
    factura5: tipo='A' + descripcion='FACTURA - CTA CTE'
    """
    clase, letra = comp.get("clase"), comp.get("letra")

    if letra and not _RE_LETRA.match(letra):
        # 'tipo' trajo algo que no es una letra: en realidad es la clase
        clase, letra = clase or letra, None

    if clase and not letra:
        m = re.match(r"^(.*?)\s+([A-M])$", clase)
        if m:
            clase, letra = m.group(1), m.group(2)

    comp["clase"] = a_texto(clase)
    comp["letra"] = letra.upper() if letra else None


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

            # factura4 anida `comprobante` pero deja `tipo_comprobante` y
            # `cod_tipo` colgando de la raíz. Sin este respaldo, la clase y el
            # código del comprobante se pierden. Se limita a `comprobante` y
            # `otros` a propósito: hacerlo en `emisor` o `cliente` invitaría a
            # que un `cuit` suelto de la raíz se cuele en la sección equivocada.
            if valor is None and seccion in ("comprobante", "otros"):
                valor, _ = fuente.buscar(fuente.raw, "", alias)

            # `otros` no tiene contenedor: vendedor vive en la raíz (factura5),
            # en `pie` (factura2) o en `cliente` (factura6).
            if valor is None and seccion == "otros":
                for k, v in fuente.raw.items():
                    if isinstance(v, dict):
                        valor, _ = fuente.buscar(v, str(k), alias)
                        if valor is not None:
                            break

            doc[seccion][campo] = _normalizar_valor(seccion, campo, valor)

    # el CAE aparece como dict {numero, vencimiento} o como string suelto
    cae_crudo = raw.get("cae")
    if isinstance(cae_crudo, str):
        doc["cae"]["numero"] = a_texto(cae_crudo)
        fuente.consumidas.add("cae")
    if doc["cae"]["vencimiento"] is None:
        v, _ = fuente.buscar(raw, "", ["vencimiento_cae"])
        doc["cae"]["vencimiento"] = a_fecha(v)
    # factura4 esconde el CAE adentro del bloque comprobante
    if doc["cae"]["numero"] is None:
        pref, comp = _ubicar(fuente, SECCIONES["comprobante"])
        v, _ = fuente.buscar(comp, pref, ["cae"])
        doc["cae"]["numero"] = a_texto(v)

    _partir_numero(doc["comprobante"])
    _acomodar_tipo(doc["comprobante"])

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

# factura3 queda fuera del banco de items: es un comprobante de transporte
# (remitente, remito de origen, aforo, flete), no una tabla de productos. Sus
# líneas no tienen código ni descripción de artículo, así que medir precisión
# de items sobre ella castiga al pipeline por una tarea que no es la suya.
# El archivo se conserva a propósito: sigue siendo el mejor ejemplo de que
# ninguna heurística puede asumir la forma de la tabla.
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
            "cabecera": f"{completos}/{totales}",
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
