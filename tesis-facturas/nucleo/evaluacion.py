"""evaluacion.py — cuán bien salió, con ground truth y sin él.

`esquema.py` guarda los valores lo más cerca posible de la fuente. Comparar con
tolerancia — mayúsculas, acentos, espacios — es trabajo de este módulo, y de
ninguno de los otros: mezclarlo con la normalización haría que el documento
canónico guardara valores ya deformados para una comparación puntual.

Tres preguntas, dos baratas y una cara:

    validar_aritmetica(doc)              ¿cierra cantidad x precio = importe?
    validar_totales(doc)                 ¿la suma de los items da el total?
    comparar_items(doc, doc_truth)       ¿coincide con lo que dice el papel?

Las dos primeras no necesitan ground truth: se contestan mirando un documento
solo, y sirven para ver dónde está roto el pipeline antes de compararlo contra
nada. La tercera es la que produce los números de la tesis.
"""

from __future__ import annotations

import pandas as pd

from .esquema import CAMPOS_ESENCIALES, ITEM_NUMERICOS
from .texto import colapsar_espacios, sin_acentos

__all__ = ["validar_aritmetica", "validar_totales", "comparar_items"]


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

    def cerca(a, b):
        return abs(a - b) <= max(tol_abs, tol_rel * abs(b or 1))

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
    elif cerca(t["total"], total_esperado):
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
    pend_p = list(enumerate(doc_pipeline["items"]))
    pend_t = list(enumerate(doc_truth["items"]))
    pares: list[tuple[dict, dict]] = []

    por_codigo: dict[str, list[int]] = {}
    for j, it in pend_t:
        c = _comparable("codigo", it["codigo"])
        if c:
            por_codigo.setdefault(c, []).append(j)

    usados_t: set[int] = set()
    resto_p = []
    for _, it in pend_p:
        c = _comparable("codigo", it["codigo"])
        libres = [j for j in por_codigo.get(c, []) if j not in usados_t] if c else []
        if libres:
            j = libres[0]
            usados_t.add(j)
            pares.append((it, doc_truth["items"][j]))
        else:
            resto_p.append(it)

    resto_t = [it for j, it in pend_t if j not in usados_t]
    for it_p, it_t in zip(resto_p, resto_t):
        pares.append((it_p, it_t))

    conteo = {c: {"ok": 0, "contiene": 0, "mal": 0, "faltante": 0} for c in campos}
    errores = []
    for it_p, it_t in pares:
        for c in campos:
            vp, vt = _comparable(c, it_p[c]), _comparable(c, it_t[c])
            if vt is None:
                continue
            if vp is None:
                conteo[c]["faltante"] += 1
            elif vp == vt:
                conteo[c]["ok"] += 1
            else:
                # "contiene": el valor correcto está adentro de lo leído, con
                # algo pegado. Separa perder un dato de arrastrar basura, que
                # son dos problemas distintos con dos soluciones distintas.
                # En factura1 caen acá 11 de 12 descripciones, por dos causas
                # que conviene no confundir: 4 traen el código de PROVEEDOR
                # adelante porque el OCR devuelve las dos cajas tocándose (el
                # dato está, la columna no), y 10 traen una cola que el ground
                # truth no cargó (el código de empaque: '... B12', '... B240').
                # La primera es un error del pipeline; la segunda, del corpus.
                if isinstance(vt, str) and isinstance(vp, str) and vt in vp:
                    conteo[c]["contiene"] += 1
                else:
                    conteo[c]["mal"] += 1
                errores.append({"campo": c, "esperado": it_t[c], "leido": it_p[c],
                                "codigo": it_t["codigo"]})

    filas_res = []
    for c, v in conteo.items():
        total = max(1, v["ok"] + v["contiene"] + v["mal"] + v["faltante"])
        filas_res.append({"campo": c, **v,
                          "exacta": round(v["ok"] / total, 3),
                          "laxa": round((v["ok"] + v["contiene"]) / total, 3)})
    resumen = pd.DataFrame(filas_res)

    return {"resumen": resumen,
            "errores": pd.DataFrame(errores),
            "items_pipeline": len(doc_pipeline["items"]),
            "items_truth": len(doc_truth["items"]),
            "emparejados": len(pares),
            "sin_emparejar_pipeline": max(0, len(resto_p) - len(resto_t)),
            "sin_emparejar_truth": max(0, len(resto_t) - len(resto_p))}
