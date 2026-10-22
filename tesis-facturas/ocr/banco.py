"""banco.py — medición end-to-end sobre el corpus real.

Levanta salidas de OCR ya guardadas, las pasa por el agrupado y la
estandarización, y las compara contra los ground truth normalizados.

Es además la fachada del lado de la medición: `tests/test_estandarizar.py`
importa el paso 5 desde acá y no de los módulos sueltos, de la misma forma en
que quien lo corre lo importa desde `pipeline.py`. Dos fachadas, una por cada
cosa que se hace con el pipeline: correrlo y medirlo.

    python -m ocr.banco            # resumen de las 5
    python -m ocr.banco factura2   # detalle de una

El OCR es determinista para una imagen dada, así que replayear su salida
guardada equivale a correrlo, y cuesta cero llamadas y cero GPU.

CUIDADO con qué corrida se mide: `data/ocr/` (dentro del repo, pero ignorada por
git) es la corrida VIEJA, de antes del enderezado, la misma que hay afuera en
`respuestaGeneradaOCRSinEnderezar`. Lee mejor a nivel carácter
—importe de factura2 0.523 contra 0.432, cantidad de factura6 1.0 contra 0.333—
pero no es lo que produce el pipeline de hoy, que endereza por default. La
corrida que sí corresponde es `respuestaGeneradaOCREnderezado`, y por eso es el
default de `DIR_OCR` aunque viva afuera del repo. Cambiar ese default por la carpeta de
adentro haría que el banco midiera en silencio un pipeline que ya no existe.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

from nucleo.esquema import CAMPOS_ESENCIALES, CAMPOS_ITEM, guardar_doc
from nucleo.evaluacion import (comparar_items, validar_aritmetica,
                               validar_totales)
from nucleo.ground_truth import EXCLUIDAS_ITEMS, desde_ground_truth

from .encabezado import elegir_encabezado, mapear_encabezado
from .items import desde_filas, estandarizar
from .pipeline import agrupar_filas, cargar_ocr_json, imprimir_avisos

# La fachada del lado de la medición, igual que `pipeline.py` lo es del lado de
# la extracción. El paso 5 vive repartido en seis módulos chicos —cada uno con
# una sola razón para cambiar— y ni este archivo ni `test_estandarizar.py`
# tienen por qué saber en cuál de ellos quedó cada nombre: un campo que se mueve
# de `esquema` a `items` se arregla acá, en una línea, y no en cada consumidor.
# Lo que está en `__all__` es el contrato de lo que se puede medir y probar.
__all__ = [
    # de este archivo: la corrida sobre el corpus real
    "facturas", "procesar", "resumen", "detalle",
    "DIR_OCR", "DIR_GT", "DIR_SALIDA",
    # el paso 5, para probarlo con filas sintéticas
    "desde_filas", "estandarizar", "desde_ground_truth",
    "elegir_encabezado", "mapear_encabezado",
    "CAMPOS_ITEM", "CAMPOS_ESENCIALES", "EXCLUIDAS_ITEMS",
    # medición
    "comparar_items", "validar_aritmetica", "validar_totales", "guardar_doc",
    # replay de OCR guardado
    "agrupar_filas", "cargar_ocr_json", "imprimir_avisos",
]

# Las salidas de OCR viven afuera del repo, una carpeta por corrida
# (`respuestaGeneradaOCREnderezado`, y las que vengan). Las variables de entorno
# permiten medir una corrida vieja contra el mismo ground truth sin tocar el código:
#
#     DIR_OCR=../imagenes/respuestaGeneradaOCRSinEnderezar python3 banco.py
DIR_OCR = Path(os.environ.get("DIR_OCR", "../imagenes/respuestaGeneradaOCREnderezado"))
DIR_GT = Path(os.environ.get("DIR_GT", "../imagenes/respuestaEsperada"))

# Dónde queda la salida del paso 5. Va al lado de las otras dos y no adentro
# del repo: son los mismos datos de facturas reales que ya viven afuera, y
# tenerlos en dos lugares distintos es la forma segura de que uno se versione
# por accidente.
DIR_SALIDA = Path(os.environ.get("DIR_SALIDA", "../imagenes/respuestaPipelineOCR"))


def facturas() -> list[str]:
    nombres = sorted(p.name.split("_")[0] for p in DIR_OCR.glob("*_res.json"))
    return [n for n in nombres if n not in EXCLUIDAS_ITEMS]


def procesar(nombre: str, modo: str = "x", guardar_en: Path | None = None):
    res = cargar_ocr_json(DIR_OCR / f"{nombre}_tabla_res.json")
    filas = agrupar_filas(res)
    doc, avisos = desde_filas(filas, modo=modo)
    truth, _ = desde_ground_truth(DIR_GT / f"{nombre}.json")
    if guardar_en is not None:
        guardar_doc(doc, Path(guardar_en) / f"{nombre}.json")
    return filas, doc, avisos, truth


def resumen(modo: str = "x", guardar_en: Path | None = None) -> pd.DataFrame:
    out = []
    for n in facturas():
        filas, doc, avisos, truth = procesar(n, modo=modo, guardar_en=guardar_en)
        r = comparar_items(doc, truth)
        v = validar_aritmetica(doc)
        fila = {"factura": n, "filas_ocr": len(filas),
                "items": len(doc["items"]), "esperados": len(truth["items"]),
                "conflictos": len(avisos["conflictos"]),
                "arit_ok": int((v.estado == "ok").sum()) if len(v) else 0}
        f = r["resumen"].set_index("campo")
        for c in CAMPOS_ESENCIALES:
            fila[c] = f.loc[c, "exacta"] if c in f.index else None
            laxa = f.loc[c, "laxa"] if c in f.index else None
            if laxa is not None and laxa != fila[c]:
                fila[c] = f"{fila[c]} ({laxa})"
        out.append(fila)
    return pd.DataFrame(out)


def detalle(nombre: str, modo: str = "x", guardar_en: Path | None = None) -> None:
    filas, doc, avisos, truth = procesar(nombre, modo=modo, guardar_en=guardar_en)
    print(f"=== {nombre} — {len(filas)} filas de OCR, modo '{modo}'\n")
    imprimir_avisos(avisos)
    print(f"\nitems: {len(doc['items'])} (ground truth: {len(truth['items'])})")

    v = validar_aritmetica(doc)
    if len(v):
        print("\naritmética:", dict(v.estado.value_counts()))

    r = comparar_items(doc, truth)
    print("\nprecisión por campo:")
    print(r["resumen"].to_string(index=False))
    print(f"emparejados {r['emparejados']} | sin emparejar: "
          f"pipeline {r['sin_emparejar_pipeline']}, truth {r['sin_emparejar_truth']}")
    if len(r["errores"]):
        print(f"\nprimeros errores ({len(r['errores'])} en total):")
        print(r["errores"].head(12).to_string(index=False))


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 40)
    # Sólo el modo "x" escribe: el posicional es la línea de base y guardarlo
    # pisaría la salida real con la que existe para quedar peor.
    if len(sys.argv) > 1:
        modo = sys.argv[2] if len(sys.argv) > 2 else "x"
        detalle(sys.argv[1], modo=modo,
                guardar_en=DIR_SALIDA if modo == "x" else None)
    else:
        print("modo x (asignación por superposición con la franja de columna)")
        print(resumen("x", guardar_en=DIR_SALIDA).to_string(index=False))
        print("\nmodo posicional (línea de base)")
        print(resumen("posicional").to_string(index=False))
    print(f"\nsalida del paso 5 en {DIR_SALIDA}/")
