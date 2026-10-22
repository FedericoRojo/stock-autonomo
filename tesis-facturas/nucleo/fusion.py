"""fusion.py — varias hojas de la misma factura → un solo `doc` canónico.

El problema que resuelve
------------------------
Una factura extensa se fotografía en dos hojas. Cada hoja entra al pipeline por
su cuenta y sale como un `doc` completo —porque cada hoja *es* una factura bien
formada: trae encabezado, tabla y recuadro de totales— pero las dos describen el
mismo comprobante y hay que medirlas como uno.

Vive en `nucleo/` y no en `llm/` porque es una operación sobre el **contrato**:
toma `doc`s y devuelve un `doc`. No sabe que existe un LLM, no importa `openai`
ni `paddleocr`, y el pipeline A va a necesitar exactamente lo mismo el día que
mida facturas de varias hojas. Ponerla del lado de un pipeline obligaría al otro
a reimplementarla, y ahí las dos fusiones empezarían a diferir en los bordes —
que es justo donde una fusión se equivoca.

Las dos reglas, y por qué
-------------------------
**`items` se concatena en el orden de las hojas, sin deduplicar.** Un item
repetido es información: puede ser una línea que el emisor cargó dos veces.
Borrarlo acá lo escondería del conteo contra el ground truth.

**`totales` se toma como bloque entero de la última hoja que traiga alguno.** No
campo por campo: el recuadro de totales pertenece a *una* hoja, y armarlo con
partes de varias produce un recuadro que no existió nunca, que puede fallar
`evaluacion.validar_totales` por un motivo inventado.

La hoja que no gana no se descarta en silencio: se avisa qué campos traía. En
`factura2` eso no es teórico — la hoja 1 tiene el recuadro vacío salvo por la
leyenda `TRANSPORTE: 391868.27`, que es el arrastre, y el modelo la lee como si
fuera el `total`. Fusionar con "el primer valor no nulo gana" daría
`total = 391.868,27` cuando el total real es 474.160,61, y lo peor es que la
verificación *pasaría*: la suma de los items da 391.888,96, así que el recuadro
cerraría contra el número equivocado. Un error que se autovalida es peor que uno
que se nota.

La excepción `iva_incluido`
---------------------------
Ese campo no es un número del recuadro: dice si los precios unitarios de los
items ya traen el IVA adentro, y eso es verdad del documento entero. Se resuelve
mirando **todas** las hojas y no sólo la ganadora, porque la hoja que mejor puede
contestarlo suele ser justamente la que el bloque atómico descarta: en
`factura2`, la hoja 1 es la que tiene los 44 precios unitarios y la hoja 2 tiene
la tabla vacía, sin un solo precio que mirar. Sin la excepción se perdería un
`false` correcto y saltaría de gusto el aviso de "21% de diferencia que no es un
error de lectura".

Si dos hojas se contradicen ahí, se avisa en vez de elegir: dos hojas que no
coinciden en si los precios llevan IVA son un problema para mirar, no un empate
para resolver con una regla.

    from nucleo.fusion import fusionar

    doc, avisos = fusionar([doc_hoja1, doc_hoja2])
"""

from __future__ import annotations

import copy

from .esquema import ESQUEMA, documento_vacio

__all__ = ["CAMPOS_RECUADRO", "fusionar"]

# Los campos que forman el recuadro de totales propiamente dicho. `iva_incluido`
# queda afuera porque no se fusiona con ellos: ver la excepción en el encabezado.
CAMPOS_RECUADRO = tuple(c for c in ESQUEMA["totales"] if c != "iva_incluido")


def _campos_con_valor(doc: dict) -> list[str]:
    """Qué campos del recuadro trae esta hoja. Vacío = no trajo recuadro."""
    return [c for c in CAMPOS_RECUADRO if doc["totales"].get(c) is not None]


def _hojas_con_mismos_items(docs: list[dict]) -> list[str]:
    """Un aviso por cada par de hojas que trae exactamente los mismos items.

    Casi siempre es la misma foto subida dos veces. Se avisa y no se deduplica:
    cuáles items sobran lo decide quien mira, no esta función.
    """
    avisos: list[str] = []
    for primera, hoja in enumerate(docs):
        for segunda, otra in enumerate(docs[primera + 1:], start=primera + 1):
            if hoja["items"] and hoja["items"] == otra["items"]:
                avisos.append(
                    f"las hojas {primera + 1} y {segunda + 1} traen exactamente "
                    f"los mismos {len(hoja['items'])} items "
                    f"(¿la misma foto dos veces?)")
    return avisos


def _recuadro_totales(docs: list[dict]) -> tuple[dict, list[str]]:
    """El recuadro de totales: bloque entero de la última hoja que traiga alguno.

    Devuelve los `CAMPOS_RECUADRO` de la hoja ganadora (vacío si ninguna trajo
    recuadro) y un aviso por cada hoja cuyos totales se descartaron.
    """
    con_recuadro = [posicion for posicion, hoja in enumerate(docs)
                    if _campos_con_valor(hoja)]
    if not con_recuadro:
        return {}, ["ninguna hoja trajo el recuadro de totales: sin él "
                    "`validar_totales` no puede cerrar la factura"]

    ganadora = con_recuadro[-1]
    recuadro = {campo: docs[ganadora]["totales"].get(campo)
                for campo in CAMPOS_RECUADRO}
    avisos: list[str] = []
    for descartada in con_recuadro[:-1]:
        campos = ", ".join(_campos_con_valor(docs[descartada]))
        avisos.append(
            f"la hoja {descartada + 1} traía totales que se descartaron ({campos}); "
            f"gana el recuadro de la hoja {ganadora + 1}. En una hoja que no "
            f"es la última eso suele ser el TRANSPORTE leído como total")
    return recuadro, avisos


def _iva_incluido_de_todas_las_hojas(docs: list[dict]) -> tuple[bool | None, list[str]]:
    """`iva_incluido`: la excepción. Mira todas las hojas, no sólo la ganadora.

    Devuelve el valor de la última hoja que lo declaró (`None` si ninguna) y un
    aviso si las hojas se contradicen.
    """
    declarado = [(posicion, hoja["totales"]["iva_incluido"])
                 for posicion, hoja in enumerate(docs)
                 if hoja["totales"].get("iva_incluido") is not None]
    if not declarado:
        return None, []

    avisos: list[str] = []
    if len({valor for _, valor in declarado}) > 1:
        detalle = ", ".join(f"hoja {posicion + 1}: {valor}"
                            for posicion, valor in declarado)
        avisos.append(f"las hojas no coinciden en `iva_incluido` ({detalle}); "
                      f"queda el de la última que lo declaró")
    return declarado[-1][1], avisos


def fusionar(docs: list[dict]) -> tuple[dict, list[str]]:
    """Las hojas de una factura, en orden → un `doc` canónico + avisos.

    Devuelve avisos en vez de lanzar, igual que `items.estandarizar` y que
    `llm.extraccion.a_documento`: una factura cuyas hojas no cierran del todo
    sigue siendo medible, y el aviso es el que explica por qué el número bajó.

    Con una sola hoja devuelve una copia idéntica y sin avisos. Esa identidad es
    lo que garantiza que meter la fusión en el camino no mueva un pelo a las
    facturas de una hoja, que son la mayoría del corpus.
    """
    if not docs:
        return documento_vacio(), ["no se recibió ninguna hoja para fusionar"]
    if len(docs) == 1:
        return copy.deepcopy(docs[0]), []

    avisos: list[str] = []
    doc = documento_vacio()

    for hoja in docs:
        doc["items"].extend(copy.deepcopy(hoja["items"]))

    avisos.extend(_hojas_con_mismos_items(docs))

    recuadro, avisos_recuadro = _recuadro_totales(docs)
    doc["totales"].update(recuadro)
    avisos.extend(avisos_recuadro)

    iva_incluido, avisos_iva = _iva_incluido_de_todas_las_hojas(docs)
    doc["totales"]["iva_incluido"] = iva_incluido
    avisos.extend(avisos_iva)

    return doc, avisos
