"""evaluacion.py — cuán bien salió, con ground truth y sin él.

`esquema.py` guarda los valores lo más cerca posible de la fuente. Comparar con
tolerancia — mayúsculas, acentos, espacios — es trabajo de este módulo, y de
ninguno de los otros: mezclarlo con la normalización haría que el documento
canónico guardara valores ya deformados para una comparación puntual.

Dos preguntas, una barata y otra cara:

    validar_aritmetica(doc)              ¿cierra cantidad x precio = importe?
    comparar_items(doc, doc_truth)       ¿coincide con lo que dice el papel?

La primera no necesita ground truth: sirve para ver dónde está roto el pipeline
antes de compararlo contra nada. La segunda es la que produce los números de la
tesis.
"""

from __future__ import annotations

import pandas as pd

from esquema import CAMPOS_ESENCIALES, ITEM_NUMERICOS
from texto import colapsar_espacios, sin_acentos

__all__ = ["validar_aritmetica", "comparar_items"]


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
                # En factura1 la descripción trae el código de barras adelante
                # porque el OCR devuelve las dos cajas tocándose: el dato está,
                # la columna no.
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
