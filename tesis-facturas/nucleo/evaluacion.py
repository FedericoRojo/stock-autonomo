"""evaluacion.py — cuán bien salió, con ground truth y sin él.

`esquema.py` guarda los valores lo más cerca posible de la fuente. Comparar con
tolerancia — mayúsculas, acentos, espacios — es trabajo de este módulo, y de
ninguno de los otros: mezclarlo con la normalización haría que el documento
canónico guardara valores ya deformados para una comparación puntual.

Cuatro preguntas, tres baratas y una cara:

    validar_aritmetica(doc)              ¿cierra cantidad x precio = importe?
    validar_totales(doc)                 ¿la suma de los items da el total?
    detectar_iva(doc)                    ¿la suma da el total, o el total con 21%?
    comparar_items(doc, doc_truth)       ¿coincide con lo que dice el papel?

Las tres primeras no necesitan ground truth: se contestan mirando un documento
solo, y sirven para ver dónde está roto el pipeline antes de compararlo contra
nada. La última es la que produce los números de la tesis.
"""

from __future__ import annotations

import pandas as pd

from .esquema import CAMPOS_ESENCIALES, ITEM_NUMERICOS
from .texto import colapsar_espacios, sin_acentos

__all__ = ["validar_aritmetica", "validar_totales", "detectar_iva",
           "comparar_items"]


def _cerca(a: float, b: float, tol_abs: float, tol_rel: float) -> bool:
    """Igualdad de importes con tolerancia absoluta y relativa a la vez."""
    return abs(a - b) <= max(tol_abs, tol_rel * abs(b or 1))


def validar_aritmetica(doc: dict, tol_rel: float = 0.01) -> pd.DataFrame:
    """`cantidad × precio ≈ importe`, línea por línea.

    No necesita ground truth: sirve para ver dónde está roto el pipeline antes
    de compararlo contra nada, y es el filtro que decide qué filas valdría la
    pena mandarle a un LLM.
    """
    filas = []
    for i, it in enumerate(doc["items"]):
        cant, precio, imp = it["cantidad"], it["precio_unitario"], it["importe"]
        esperado = None
        if cant is not None and precio is not None:
            esperado = cant * precio
            if it["descuento_pct"]:
                esperado *= 1 - it["descuento_pct"] / 100
        if esperado is None or imp is None:
            estado = "incompleta"
            dif = None
        else:
            dif = imp - esperado
            estado = "ok" if abs(dif) <= max(0.02, tol_rel * abs(imp)) else "falla"
        filas.append({"i": i, "codigo": it["codigo"], "cantidad": cant,
                      "precio": precio, "importe": imp, "esperado": esperado,
                      "dif": dif, "estado": estado})
    return pd.DataFrame(filas)


def validar_totales(doc: dict, tol_abs: float = 1.0,
                    tol_rel: float = 0.005) -> dict:
    """¿La suma de los items da el total? Y si no, ¿es por el IVA?

    Contesta la identidad del recuadro de totales:

        neto  = suma_de_items - descuento
        total = neto + iva + percepciones

    y el caso en que los precios ya vienen con el IVA adentro (`iva_incluido`),
    donde el IVA no se suma de nuevo porque ya está contado en cada línea.

    Para qué sirve, más allá de validar una factura suelta: cuando se crucen
    este pipeline y el pipeline LLM, va a haber diferencias del 21% que NO son
    errores de lectura sino los dos lados mirando distinto lado del IVA. El
    `dif_pct` de acá es lo que permite distinguir "leyó mal un número" de "leyó
    bien el otro precio": una diferencia que cae en el 21% (o en el 10,5%) con
    los dos netos sanos es un desacuerdo de convención, no de OCR.

    La tolerancia es absoluta y relativa a la vez porque las dos fallan solas:
    el subtotal impreso viene redondeado contra la suma real de las líneas
    (factura1 se lleva 0,77; factura6, 0,80) y eso no escala con el monto, pero
    un error de OCR en una factura de seis cifras sí.
    """
    t = doc["totales"]
    importes = [it["importe"] for it in doc["items"] if it["importe"] is not None]
    suma = round(sum(importes), 2) if importes else None
    faltan = len(doc["items"]) - len(importes)

    neto_esperado = None
    if suma is not None:
        neto_esperado = round(suma - (t["descuento"] or 0), 2)

    # Con el IVA adentro de los precios, el total ya lo trae contado: sumarlo
    # otra vez daría 21% de más, que es exactamente el error que este campo
    # existe para no cometer.
    base = neto_esperado if t["neto"] is None else t["neto"]
    total_esperado = None
    if base is not None:
        total_esperado = round(
            base + (0 if t["iva_incluido"] else (t["iva"] or 0))
            + (t["percepciones"] or 0), 2)

    dif = (round(doc["totales"]["total"] - total_esperado, 2)
           if t["total"] is not None and total_esperado is not None else None)
    dif_pct = (round(100 * dif / total_esperado, 2)
               if dif is not None and total_esperado else None)

    if t["total"] is None or total_esperado is None or faltan:
        estado = "incompleta"
    elif _cerca(t["total"], total_esperado, tol_abs, tol_rel):
        estado = "ok"
    else:
        estado = "falla"

    return {
        "suma_items": suma,
        "items_sin_importe": faltan,
        "neto": t["neto"],
        "neto_esperado": neto_esperado,
        "dif_neto": (round(t["neto"] - neto_esperado, 2)
                     if t["neto"] is not None and neto_esperado is not None
                     else None),
        "iva": t["iva"],
        "iva_incluido": t["iva_incluido"],
        "total": t["total"],
        "total_esperado": total_esperado,
        "dif": dif,
        "dif_pct": dif_pct,
        "estado": estado,
    }


def detectar_iva(doc: dict, tol_abs: float = 1.0, tol_rel: float = 0.005) -> str:
    """¿Los precios de fila traen el IVA adentro? Lo dice la suma, no el flag.

        suma de las filas ≈ total           → "iva_incluido"
        suma de las filas × 1,21 ≈ total    → "iva_no_incluido"
        ninguna de las dos                  → "indistinguible"

    Es un chequeo simple a propósito: no mira descuento global, percepciones ni
    el IVA impreso, y sólo prueba la alícuota del 21%. Por eso una factura con
    descuento global (factura4: 12.396,70 × 1,21 da 15.000 contra 13.500,01)
    sale "indistinguible", y está bien que así sea: es un aviso, no un veredicto.
    Sin total o sin importes también es "indistinguible".
    """
    total = doc["totales"]["total"]
    importes = [it["importe"] for it in doc["items"] if it["importe"] is not None]
    if total is None or not importes:
        return "indistinguible"
    suma = sum(importes)
    if _cerca(suma, total, tol_abs, tol_rel):
        return "iva_incluido"
    if _cerca(suma * 1.21, total, tol_abs, tol_rel):
        return "iva_no_incluido"
    return "indistinguible"


def _comparable(campo: str, v):
    """Valor listo para comparar: los números por valor, el texto sin ruido."""
    if v is None:
        return None
    if campo in ITEM_NUMERICOS:
        return round(float(v), 2)
    return colapsar_espacios(sin_acentos(str(v)).upper())


def comparar_items(doc_pipeline: dict, doc_truth: dict,
                   campos: tuple[str, ...] = CAMPOS_ESENCIALES) -> dict:
    """Empareja items y mide acierto por campo.

    Emparejamiento por `codigo` cuando los dos lados lo tienen (es el campo más
    discriminante y el que menos se parte); las líneas sin código se emparejan
    por orden entre las que quedaron sueltas. Las que no emparejan se cuentan
    aparte: una fila fusionada aparece como un item de más y uno faltante, y
    eso no se puede esconder dentro de un promedio por campo.
    """
    pares_emparejados, sin_emparejar_pipeline, sin_emparejar_truth = \
        _emparejar_items(doc_pipeline["items"], doc_truth["items"])
    conteo_por_campo, errores = _contar_aciertos_por_campo(pares_emparejados,
                                                           campos)
    return {"resumen": _resumir_aciertos_por_campo(conteo_por_campo),
            "errores": pd.DataFrame(errores),
            "items_pipeline": len(doc_pipeline["items"]),
            "items_truth": len(doc_truth["items"]),
            "emparejados": len(pares_emparejados),
            "sin_emparejar_pipeline": len(sin_emparejar_pipeline),
            "sin_emparejar_truth": len(sin_emparejar_truth)}


def _emparejar_items(items_pipeline: list[dict], items_truth: list[dict]
                     ) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Por código primero; los que quedan, por orden.

    Devuelve los pares y los items de cada lado que se quedaron sin pareja.
    """
    pares_emparejados, resto_pipeline, resto_truth = \
        _emparejar_por_codigo(items_pipeline, items_truth)
    cantidad_por_orden = min(len(resto_pipeline), len(resto_truth))
    pares_emparejados += zip(resto_pipeline, resto_truth)
    return (pares_emparejados,
            resto_pipeline[cantidad_por_orden:],
            resto_truth[cantidad_por_orden:])


def _emparejar_por_codigo(items_pipeline: list[dict], items_truth: list[dict]
                          ) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Empareja los items con el mismo código en los dos lados.

    Devuelve los pares y, en su orden original, los items que quedaron sueltos.
    """
    indices_truth_por_codigo = _indices_por_codigo(items_truth)
    indices_truth_usados: set[int] = set()
    pares_emparejados = []
    resto_pipeline = []
    for item_pipeline in items_pipeline:
        codigo = _comparable("codigo", item_pipeline["codigo"])
        indices_libres = [indice for indice in indices_truth_por_codigo.get(codigo, [])
                          if indice not in indices_truth_usados]
        if codigo and indices_libres:
            indices_truth_usados.add(indices_libres[0])
            pares_emparejados.append((item_pipeline, items_truth[indices_libres[0]]))
        else:
            resto_pipeline.append(item_pipeline)

    resto_truth = [item_truth for indice, item_truth in enumerate(items_truth)
                   if indice not in indices_truth_usados]
    return pares_emparejados, resto_pipeline, resto_truth


def _indices_por_codigo(items: list[dict]) -> dict[str, list[int]]:
    """Código comparable → posiciones de los items que lo tienen, en orden."""
    indices_por_codigo: dict[str, list[int]] = {}
    for indice, item in enumerate(items):
        codigo = _comparable("codigo", item["codigo"])
        if codigo:
            indices_por_codigo.setdefault(codigo, []).append(indice)
    return indices_por_codigo


def _contar_aciertos_por_campo(pares_emparejados: list[tuple[dict, dict]],
                               campos: tuple[str, ...]
                               ) -> tuple[dict[str, dict[str, int]], list[dict]]:
    """Cuenta, campo por campo, cuántos pares salieron bien, mal o faltando.

    Devuelve el conteo y la lista de errores ("contiene" y "mal") para mirarlos.
    """
    conteo_por_campo = {campo: {"ok": 0, "contiene": 0, "mal": 0, "faltante": 0}
                        for campo in campos}
    errores = []
    for item_pipeline, item_truth in pares_emparejados:
        for campo in campos:
            resultado = _clasificar_lectura(
                leido=_comparable(campo, item_pipeline[campo]),
                esperado=_comparable(campo, item_truth[campo]))
            if resultado is None:
                continue
            conteo_por_campo[campo][resultado] += 1
            if resultado in ("contiene", "mal"):
                errores.append({"campo": campo, "esperado": item_truth[campo],
                                "leido": item_pipeline[campo],
                                "codigo": item_truth["codigo"]})
    return conteo_por_campo, errores


def _clasificar_lectura(leido, esperado) -> str | None:
    """Cómo salió un campo: "ok", "contiene", "mal" o "faltante".

    None si el ground truth no tiene el campo: no hay contra qué medir.

    "contiene": el valor correcto está adentro de lo leído, con algo pegado.
    Separa perder un dato de arrastrar basura, que son dos problemas distintos
    con dos soluciones distintas. En factura1 caen acá 11 de 12 descripciones,
    por dos causas que conviene no confundir: 4 traen el código de PROVEEDOR
    adelante porque el OCR devuelve las dos cajas tocándose (el dato está, la
    columna no), y 10 traen una cola que el ground truth no cargó (el código de
    empaque: '... B12', '... B240'). La primera es un error del pipeline; la
    segunda, del corpus.
    """
    if esperado is None:
        return None
    if leido is None:
        return "faltante"
    if leido == esperado:
        return "ok"
    if isinstance(esperado, str) and isinstance(leido, str) and esperado in leido:
        return "contiene"
    return "mal"


def _resumir_aciertos_por_campo(conteo_por_campo: dict[str, dict[str, int]]
                                ) -> pd.DataFrame:
    """Una fila por campo: el conteo y las tasas de acierto exacta y laxa."""
    filas = []
    for campo, conteo in conteo_por_campo.items():
        total = max(1, sum(conteo.values()))
        filas.append({"campo": campo, **conteo,
                      "exacta": round(conteo["ok"] / total, 3),
                      "laxa": round((conteo["ok"] + conteo["contiene"]) / total, 3)})
    return pd.DataFrame(filas)
