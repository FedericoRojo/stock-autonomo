"""pipeline.py — la fachada del lado de la corrida. Espejo de `ocr/pipeline.py`.

    from llm.pipeline import extraer, extraer_factura, items_a_dataframe

    doc, avisos = extraer("../imagenes/factura4.jpeg")          # una hoja
    doc, avisos = extraer_factura(["../imagenes/factura2.jpeg",  # varias
                                   "../imagenes/factura2_2.jpeg"])
    items_a_dataframe(doc)

Durante un tiempo esto fue fachada y nada más, porque el pipeline B tenía un solo
paso: la imagen entra, el documento sale. Las facturas de varias hojas le
agregaron el único tramo de orquestación que tiene, y vive acá y no en
`extraccion.py` a propósito: `extraccion` es lo que habla con la API y no debería
saber que una factura puede estar repartida en varias fotos.

    hoja1.jpeg ─┐
                ├─→ un sobre por hoja ─→ un doc por hoja ─→ fusionar ─→ doc
    hoja2.jpeg ─┘

**Este módulo nunca recibe un booleano de "son la misma factura".** Recibe la
lista de imágenes ya agrupada. Qué fotos van juntas lo decide quien las sube —el
botón del frontend, o `../imagenes/hojas.json` cuando corre el banco— y para
cuando la cosa llega hasta acá esa pregunta ya está contestada. Meter el booleano
en el pipeline sería traer un detalle de la interfaz hasta el fondo del código.
"""

from __future__ import annotations

from pathlib import Path

from nucleo.esquema import (CAMPOS_ITEM, guardar_doc, items_a_dataframe,
                            documento_vacio)
from nucleo.evaluacion import detectar_iva, validar_aritmetica, validar_totales
from nucleo.fusion import fusionar

from .extraccion import (DIR_CACHE, MODELO_FACTURA, a_documento, cargar_respuesta,
                         extraer, hoja_declarada, pedir_factura, ruta_cache,
                         sobre_de)
from .prompt import PROMPT_FACTURA, FacturaLLM

__all__ = [
    # correrlo
    "extraer", "extraer_factura", "fusionar_sobres", "pedir_factura",
    "cargar_respuesta", "a_documento", "MODELO_FACTURA", "DIR_CACHE",
    "ruta_cache",
    # mirarlo
    "items_a_dataframe", "imprimir_avisos", "guardar_doc", "documento_vacio",
    "CAMPOS_ITEM",
    # validarlo sin ground truth
    "validar_aritmetica", "validar_totales", "detectar_iva",
    # el prompt, que es lo que se itera
    "PROMPT_FACTURA", "FacturaLLM",
]


def imprimir_avisos(avisos: list[str]) -> None:
    """Los avisos de `a_documento`, uno por línea. Silencio si no hubo."""
    for aviso in avisos:
        print(f"  ! {aviso}")


def _avisos_numeracion(declaradas: list[tuple[int | None, int | None]]) -> list[str]:
    """Qué dicen las hojas de sí mismas vs. cuántas llegaron.

    Sale del `Hoja: N de M` impreso en la factura, que es un dato que el
    documento regala: contesta si están todas las hojas y si vienen en orden sin
    que nadie se lo tenga que declarar al sistema. Una factura que no lo trae
    impreso no genera ningún aviso — es lo normal en las de una hoja.
    """
    avisos = []
    numeros = [h for h, _ in declaradas if h is not None]
    totales = {m for _, m in declaradas if m is not None}

    if len(totales) > 1:
        avisos.append(f"las hojas no coinciden en cuántas son: dicen "
                      f"{sorted(totales)}")
    elif totales:
        esperadas = next(iter(totales))
        if esperadas != len(declaradas):
            avisos.append(f"llegaron {len(declaradas)} hoja(s) pero la factura "
                          f"dice tener {esperadas}")

    if len(set(numeros)) != len(numeros):
        avisos.append(f"hay hojas repetidas: la numeración impresa es {numeros}")
    elif numeros != sorted(numeros):
        avisos.append(f"las hojas no vienen en orden: la numeración impresa es "
                      f"{numeros}")
    return avisos


def fusionar_sobres(sobres: list[dict], verbose: bool = True) -> tuple[dict, list[str]]:
    """Las respuestas crudas de las hojas de una factura → un `doc` + avisos.

    Es el único lugar donde vive la secuencia completa, y por eso la usan tanto
    `extraer_factura` (que corre desde las imágenes) como `banco.procesar` (que
    corre desde el caché): si estuviera escrita en los dos, un arreglo en el
    orden de las hojas tendría que hacerse dos veces.

    Con un solo sobre el `doc` es idéntico al de `a_documento` — `fusionar` de
    una hoja lo devuelve tal cual. Esa identidad es lo que permite meter esto en
    el camino de todas las facturas sin mover a las que tienen una sola hoja.
    Los avisos sí suman uno siempre, el de `detectar_iva`, que se calcula sobre
    la factura ya fusionada: con varias hojas, las filas están en unas y el
    total en otra.
    """
    varias = len(sobres) > 1
    docs, avisos = [], []
    for i, sobre in enumerate(sobres, start=1):
        doc, av = a_documento(sobre, verbose=verbose)
        docs.append(doc)
        # El prefijo sólo cuando hay varias hojas: en una factura de una sola
        # sería ruido, y además cambiaría el texto de avisos ya conocidos.
        if varias:
            avisos.extend(f"hoja {i}: {aviso}" for aviso in av)
        else:
            avisos.extend(av)

    if varias:
        avisos.extend(_avisos_numeracion([hoja_declarada(s) for s in sobres]))

    doc, av_fusion = fusionar(docs)
    avisos.extend(av_fusion)
    avisos.append(_aviso_iva(doc))
    return doc, avisos


def _aviso_iva(doc: dict) -> str:
    """El resultado de `detectar_iva`, con los dos números que lo explican."""
    suma = sum(it["importe"] for it in doc["items"] if it["importe"] is not None)
    return (f"IVA: {detectar_iva(doc)} (suma de filas {suma:.2f}, "
            f"total {doc['totales']['total']})")


def extraer_factura(rutas: str | Path | list, modelo: str = MODELO_FACTURA,
                    usar_cache: bool = True,
                    verbose: bool = True) -> tuple[dict, list[str]]:
    """Las hojas de UNA factura, en orden → un `doc` canónico + avisos.

    El orden de `rutas` es el orden de las hojas: la última es la que manda en el
    recuadro de totales. Una sola imagen (o una lista de una) es el caso normal y
    da exactamente lo mismo que `extraer`.

    Con el caché frío **esto llama a la API una vez por hoja**.
    """
    if isinstance(rutas, (str, Path)):
        rutas = [rutas]
    sobres = [sobre_de(r, modelo, usar_cache, verbose) for r in rutas]
    return fusionar_sobres(sobres, verbose=verbose)
