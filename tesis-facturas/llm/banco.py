"""banco.py — medición end-to-end del pipeline B sobre el corpus real.

Espejo exacto de `ocr/banco.py`: mismas funciones (`facturas`, `procesar`,
`resumen`, `detalle`), mismo ground truth, mismas métricas. La simetría es el
punto de todo el diseño — las dos tablas se ponen una al lado de la otra y se
leen igual:

    python -m ocr.banco       # pipeline A
    python -m llm.banco       # pipeline B

Nada de lo que se usa acá para medir es propio de este pipeline: `comparar_items`,
`validar_aritmetica` y `validar_totales` salen de `nucleo/evaluacion.py` sin una
línea de adaptación. Si hiciera falta adaptarlas, los dos números no serían
comparables y la comparación no querría decir nada.

Mide sobre el caché de `data/llm/` y **no llama a la API**: una corrida del banco
cuesta cero. Para refrescar el caché después de tocar el prompt:

    python -m llm.banco --refrescar

Una factura puede venir repartida en varias fotos. El caché sigue siendo por
imagen —una llamada por hoja— pero la unidad de medición es el comprobante: se
fusionan las hojas y recién ahí se compara contra el ground truth, que sigue
siendo uno solo por factura. Qué fotos van juntas lo dice `hojas.json`
(`RUTA_HOJAS`), y una factura que no figura ahí es de una hoja, como siempre.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

from nucleo.esquema import CAMPOS_ESENCIALES, CAMPOS_ITEM, guardar_doc
from nucleo.evaluacion import (comparar_items, validar_aritmetica,
                               validar_totales)
from nucleo.ground_truth import EXCLUIDAS_ITEMS, desde_ground_truth

from .extraccion import (DIR_CACHE, MODELO_FACTURA, a_documento,
                         cargar_respuesta, pedir_factura, ruta_cache)
from .pipeline import fusionar_sobres, imprimir_avisos

__all__ = [
    "facturas", "hojas_de", "procesar", "resumen", "detalle", "refrescar",
    "DIR_IMAGENES", "DIR_GT", "DIR_SALIDA", "RUTA_HOJAS",
]

# Las imágenes y el ground truth viven afuera del repo, igual que para el
# pipeline A: son facturas reales. El mismo `DIR_GT` que usa `ocr/banco.py`, a
# propósito — medir contra otro ground truth haría incomparables los resultados.
DIR_IMAGENES = Path(os.environ.get("DIR_IMAGENES", "../imagenes"))
DIR_GT = Path(os.environ.get("DIR_GT", "../imagenes/respuestaEsperada"))
DIR_SALIDA = Path(os.environ.get("DIR_SALIDA_LLM", "../imagenes/respuestaPipelineLLMKimiK31Pro"))

# Qué imágenes forman cada factura, para las que vienen en más de una hoja:
#
#     {"factura2": ["factura2.jpeg", "factura2_2.jpeg"]}
#
# El orden de la lista es el orden de las hojas. Lo que no figura es una factura
# de una sola hoja, así que el archivo puede no existir y todo sigue andando.
#
# Es una tabla explícita y no una convención de nombre (`factura2_2` = hoja 2 de
# `factura2`) por la misma razón por la que `nucleo/ground_truth.py` traduce por
# alias y no por parecido: adivinar funciona hasta que una factura se llama
# distinto, y ahí falla en silencio. Es además lo que va a escribir el frontend
# cuando exista el botón de "estas fotos son la misma factura".
RUTA_HOJAS = Path(os.environ.get("RUTA_HOJAS", DIR_IMAGENES / "hojas.json"))


def facturas() -> list[str]:
    """Las facturas medibles: las que tienen ground truth y no están excluidas.

    Se listan desde el ground truth y no desde el caché, para que una factura sin
    respuesta cacheada aparezca como faltante en vez de desaparecer del resumen
    en silencio.
    """
    nombres = sorted(p.stem for p in DIR_GT.glob("*.json"))
    return [n for n in nombres if n not in EXCLUIDAS_ITEMS]


def _imagen(nombre: str) -> Path | None:
    """La foto de una factura, probando las extensiones que hay en el corpus."""
    for ext in (".jpeg", ".jpg", ".png", ".JPEG", ".JPG", ".PNG"):
        p = DIR_IMAGENES / f"{nombre}{ext}"
        if p.exists():
            return p
    return None


def _manifiesto() -> dict:
    """El contenido de `hojas.json`, o vacío si no está. No cachea: es un archivo
    de seis líneas que se edita a mano mientras se carga el corpus."""
    if not RUTA_HOJAS.exists():
        return {}
    return json.loads(RUTA_HOJAS.read_text(encoding="utf-8"))


def hojas_de(nombre: str) -> list[Path]:
    """Las imágenes de una factura, en orden de hoja.

    Una factura que no figura en el manifiesto tiene una sola hoja y se resuelve
    como siempre, por nombre. Lista vacía si no se encontró ninguna imagen: quien
    llama decide si eso es un salteo o un error.
    """
    declaradas = _manifiesto().get(nombre)
    if declaradas:
        return [DIR_IMAGENES / n for n in declaradas]
    unica = _imagen(nombre)
    return [unica] if unica is not None else []


def refrescar(nombres: list[str] | None = None,
              modelo: str = MODELO_FACTURA) -> None:
    """Vuelve a llamar a la API y reescribe el caché. **Esto sí cuesta.**

    Es lo que hay que correr después de tocar `prompt.py`: el sobre viejo
    corresponde al prompt viejo, y medirlo mediría el experimento anterior.
    """
    for n in nombres or facturas():
        imagenes = hojas_de(n)
        if not imagenes:
            print(f"  ! {n}: no encontré la imagen en {DIR_IMAGENES}")
            continue
        for i, img in enumerate(imagenes, start=1):
            detalle_hoja = f" (hoja {i} de {len(imagenes)})" if len(imagenes) > 1 else ""
            print(f"  … {n}{detalle_hoja}")
            pedir_factura(img, modelo=modelo)


def procesar(nombre: str, modelo: str = MODELO_FACTURA,
             guardar_en: Path | None = None):
    """Una factura del caché → doc, avisos y su ground truth. Cero llamadas.

    Carga un sobre por hoja y los fusiona. El ground truth sigue siendo uno solo
    por factura: la unidad de medición es el comprobante, no la foto.
    """
    sobres = [cargar_respuesta(img.stem, modelo) for img in hojas_de(nombre)]
    doc, avisos = fusionar_sobres(sobres, verbose=False)
    truth, _ = desde_ground_truth(DIR_GT / f"{nombre}.json")
    if guardar_en is not None:
        guardar_doc(doc, Path(guardar_en) / f"{nombre}.json")
    return doc, avisos, truth


def resumen(modelo: str = MODELO_FACTURA,
            guardar_en: Path | None = None) -> pd.DataFrame:
    """La tabla que se compara contra `ocr.banco.resumen()`.

    Las columnas de precisión son las mismas y salen de la misma función, así que
    las dos tablas se leen en paralelo. `filas_ocr` no existe acá —este pipeline
    no tiene filas— y en su lugar va `avisos`, que es su equivalente: lo que el
    paso se quejó de no poder hacer. `hojas` dice de cuántas fotos se armó la
    factura, que es lo que explica un `items` mucho más alto que el de al lado.
    """
    out = []
    for n in facturas():
        imagenes = hojas_de(n)
        # Una factura de varias hojas sin TODAS sus hojas cacheadas no se puede
        # medir: le faltarían items y el recuadro de totales no cerraría, que se
        # leería como un error del pipeline en vez de como un caché incompleto.
        faltantes = [img for img in imagenes
                     if not ruta_cache(img.stem, modelo).exists()]
        if not imagenes or faltantes:
            detalle_falta = ("sin caché" if len(faltantes) == len(imagenes)
                             else f"sin caché ({len(faltantes)} de {len(imagenes)} hojas)")
            out.append({"factura": n, "items": None, "esperados": None,
                        "hojas": len(imagenes), "avisos": detalle_falta})
            continue
        doc, avisos, truth = procesar(n, modelo=modelo, guardar_en=guardar_en)
        r = comparar_items(doc, truth)
        v = validar_aritmetica(doc)
        fila = {"factura": n,
                "hojas": len(imagenes),
                "items": len(doc["items"]),
                "esperados": len(truth["items"]),
                "avisos": len(avisos),
                "arit_ok": int((v.estado == "ok").sum()) if len(v) else 0,
                "iva_incl": doc["totales"].get("iva_incluido")}
        f = r["resumen"].set_index("campo")
        for c in CAMPOS_ESENCIALES:
            fila[c] = f.loc[c, "exacta"] if c in f.index else None
            laxa = f.loc[c, "laxa"] if c in f.index else None
            if laxa is not None and laxa != fila[c]:
                fila[c] = f"{fila[c]} ({laxa})"
        out.append(fila)
    return pd.DataFrame(out)


def detalle(nombre: str, modelo: str = MODELO_FACTURA,
            guardar_en: Path | None = None) -> None:
    doc, avisos, truth = procesar(nombre, modelo=modelo, guardar_en=guardar_en)
    imagenes = hojas_de(nombre)
    de_hojas = f", {len(imagenes)} hojas" if len(imagenes) > 1 else ""
    print(f"=== {nombre} — pipeline LLM, modelo '{modelo}'{de_hojas}\n")
    if len(imagenes) > 1:
        for i, img in enumerate(imagenes, start=1):
            print(f"  hoja {i}: {img.name}")
        print()
    imprimir_avisos(avisos)
    print(f"\nitems: {len(doc['items'])} (ground truth: {len(truth['items'])})")

    v = validar_aritmetica(doc)
    if len(v):
        print("\naritmética:", dict(v.estado.value_counts()))

    # `validar_totales` devuelve un dict: el cierre del recuadro más el `dif_pct`,
    # que es el que distingue "leyó mal un número" de "los dos pipelines miran
    # distinto lado del IVA".
    print("\ntotales:")
    for k, v in validar_totales(doc).items():
        print(f"  {k:18} {v}")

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
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--refrescar" in sys.argv:
        print(f"llamando a la API para {len(args) or len(facturas())} factura(s)...")
        refrescar(args or None)
    if args:
        detalle(args[0], guardar_en=DIR_SALIDA)
    else:
        print(f"pipeline LLM — modelo {MODELO_FACTURA}, caché en {DIR_CACHE}/")
        print(resumen(guardar_en=DIR_SALIDA).to_string(index=False))
        print(f"\nsalida del pipeline B en {DIR_SALIDA}/")
