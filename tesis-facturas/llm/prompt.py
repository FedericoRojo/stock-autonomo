"""prompt.py — qué se le pide al modelo y con qué forma tiene que contestar.

Es el módulo que más se va a tocar: cada experimento del pipeline B es un cambio
acá. Vive solo, y sin lógica de llamada ni de parseo, para que el diff de un
experimento sea exactamente el cambio de prompt y nada más.

Los modelos pydantic no son decoración: son la traducción literal del contrato de
`nucleo/esquema.py` (`CAMPOS_ITEM` y `ESQUEMA["totales"]`). Si alguien agrega un
campo allá y no acá, `test_contrato` lo grita. Que el modelo conteste directamente
en el formato canónico es lo que evita tener una capa de alias como la que
`nucleo/ground_truth.py` necesita para los .json cargados a mano.

Todos los campos son opcionales a propósito. Una factura real puede no tener
código de barras, ni descuento, ni percepciones, y un modelo chico que se ve
obligado a completar un campo lo inventa. `None` es una respuesta legítima y
`evaluacion.comparar_items` la cuenta como faltante, que es lo que es.
"""

from __future__ import annotations

from typing import Union

from pydantic import BaseModel, Field

from nucleo.esquema import CAMPOS_ITEM, ESQUEMA

__all__ = ["Numero", "ItemFactura", "TotalesFactura", "FacturaLLM",
           "PROMPT_FACTURA"]

# Los campos numéricos aceptan también `str`, y no es una concesión: el prompt
# pide número JSON, pero el modelo devuelve `"1.250,50"` cada tantas llamadas.
# Con `float | None` pydantic rechaza ese valor y, como la validación es del
# documento entero, se pierde la factura COMPLETA por un separador.
#
# Quien sabe leer `1.250,50` es `nucleo.valores.a_numero`, que existe justamente
# porque ni el OCR ni el LLM garantizan cuál separador es el decimal, y que ya
# está medido contra el corpus. Así que el reparto es: pydantic valida la
# **forma** (qué campos hay, si items es una lista) y `valores` valida el
# **valor**. Mezclarlos hace que el validador más rígido tire el trabajo del otro.
Numero = Union[float, str, None]


class ItemFactura(BaseModel):
    """Una línea de la tabla de items. Espeja `CAMPOS_ITEM`."""

    codigo: str | None = Field(
        None, description="código de artículo tal como figura en la fila")
    descripcion: str | None = Field(
        None, description="descripción del producto, sin el código")
    cantidad: Numero = None
    unidad: str | None = Field(None, description="UN, KG, LT, etc. si figura")
    precio_unitario: Numero = None
    descuento_pct: Numero = Field(
        None, description="porcentaje de bonificación de la línea, si figura")
    importe: Numero = Field(
        None, description="total de la línea: cantidad x precio_unitario")
    codigo_barras: str | None = Field(
        None, description="EAN o UPC: 8, 12 o 13 dígitos. No es el código de "
                          "artículo ni el del proveedor")
    codigo_proveedor: str | None = Field(
        None, description="código del artículo en el sistema del proveedor; "
                          "puede coincidir con `codigo`")


class TotalesFactura(BaseModel):
    """El recuadro de totales. Espeja `ESQUEMA["totales"]`.

    No es un producto sino un verificador: con esto `evaluacion.validar_totales`
    contesta `total == (neto - descuento) + iva + percepciones` sin necesidad de
    ground truth.
    """

    neto: Numero = Field(
        None, description="base gravada: suma de los items ya descontado el "
                          "descuento global")
    descuento: Numero = None
    iva: Numero = None
    percepciones: Numero = None
    total: Numero = None
    iva_incluido: bool | None = Field(
        None, description="true si los precios unitarios de los items YA "
                          "incluyen el IVA (factura B o C); false si no (A)")


class FacturaLLM(BaseModel):
    """Lo que se espera de una llamada. `extraccion.a_documento` lo pasa a `doc`.

    `hoja` y `de_hojas` son la excepción a que este modelo sea la traducción
    literal de `nucleo/esquema.py`: **no entran al `doc` canónico**. Son metadata
    de la imagen, no contenido de la factura, y meterlos en el contrato obligaría
    a `ocr/` a producirlos para seguir siendo comparable.

    Existen porque las facturas de varias hojas traen impreso `Hoja: 1 de 2`, y
    ese dato contesta gratis dos preguntas que si no habría que adivinar: si
    están todas las hojas, y si vienen en orden. `pipeline.fusionar_sobres` los
    usa para avisar y después los tira.
    """

    items: list[ItemFactura] = Field(default_factory=list)
    totales: TotalesFactura = Field(default_factory=TotalesFactura)
    hoja: int | None = Field(
        None, description="número de esta hoja, si la factura dice 'Hoja: N de M'")
    de_hojas: int | None = Field(
        None, description="cuántas hojas tiene la factura, del mismo 'Hoja: N de M'")


# El `iva_incluido` se pide explícitamente y no se deduce: es el flag que evita
# el falso positivo al cruzar los dos pipelines. Si uno lee precios con IVA y el
# otro sin, la diferencia va a ser del 21% y no va a ser un error de lectura.
#
# OJO con pedir ejemplos con valores concretos: en `ocr/vision.py` el modelo
# copiaba textual el ejemplo del prompt cuando la tarea le costaba. Van
# marcadores de posición, no números.
#
# La regla de `codigo_barras` está porque el modelo rellenaba por inercia: en
# factura1 copió el código de artículo ahí en 11 de 12 filas, contra la regla
# de "si no figura, poné null" que ya estaba dos líneas más arriba. Que la
# columna 'Cód. Barras' esté vacía y que la de al lado sea 'Cód. Prov' no se
# deduce del nombre del campo; el largo del número sí, y por eso la regla da un
# test objetivo (8/12/13 dígitos) en vez de pedirle que mire mejor. La fila del
# item 251525 de esa misma factura muestra que la distinción no es teórica:
# trae 6998818020324, un EAN-13 válido, donde las otras once repiten el código
# interno del emisor.
#
# Las reglas de hoja (tabla vacía, recuadro vacío, TRANSPORTE) están por
# `factura2`, que viene en dos fotos. La del TRANSPORTE es la que más importa:
# el recuadro de la hoja 1 está vacío salvo por la leyenda
# `TRANSPORTE: 391868.27`, que es el arrastre hacia la hoja siguiente, y el
# modelo lo devolvía como `total`. Con ese valor, fusionar las dos hojas daba
# `total = 391.868,27` en lugar de 474.160,61 — y la verificación pasaba igual,
# porque la suma de los items da 391.888,96 y cerraba contra el número
# equivocado. Un error que se autovalida no lo agarra ninguna métrica: hay que
# no cometerlo.
#
# Las otras dos reglas son el permiso para contestar poco. Una hoja puede tener
# la tabla vacía (la hoja 2 de factura2 no tiene un solo item) y un recuadro
# vacío, y sin decírselo el modelo rellena: es la misma inercia que ya se vio en
# `codigo_barras` acá arriba y en el ejemplo copiado de `ocr/vision.py`.
PROMPT_FACTURA = (
    "Sos un extractor de datos de facturas argentinas. Te paso la foto de una "
    "factura y tenés que devolver su contenido estructurado.\n"
    "\n"
    "Puede ser UNA HOJA de una factura de varias. Extraé lo que hay en ESTA "
    "hoja, sin inventar lo que estaría en las otras.\n"
    "\n"
    "Extraé TRES cosas:\n"
    "1. `items`: una entrada por cada línea de la tabla de productos. NO "
    "incluyas subtotales, ni el recuadro de totales, ni líneas de texto libre "
    "que no sean un producto.\n"
    "2. `totales`: el recuadro de totales del pie.\n"
    "3. `hoja` y `de_hojas`: si la factura dice 'Hoja: 1 de 2' o 'Pág. 1/2', "
    "poné 1 y 2. Si no lo dice, null en los dos.\n"
    "\n"
    "Reglas que importan:\n"
    "- Transcribí los números tal como los leés, sin recalcular nada. Si "
    "`cantidad x precio_unitario` no da `importe`, dejá los tres como figuran: "
    "esa inconsistencia es información, y corregirla la borra.\n"
    "- Los números argentinos usan '.' para miles y ',' para decimales: "
    "`1.234,56` es mil doscientos treinta y cuatro con cincuenta y seis. "
    "Devolvelos como número JSON con punto decimal.\n"
    "- Si un campo no figura en la factura, poné null. NO lo inventes y NO "
    "pongas 0 para decir 'no hay'.\n"
    "- `codigo` es el código de artículo, y va separado de `descripcion`.\n"
    "- `codigo_barras` es un EAN o UPC: 8, 12 o 13 dígitos. Si el número "
    "que leés no tiene esa forma, NO es un código de barras. "
    "`codigo_proveedor` es el código con el que el proveedor nombra al "
    "artículo, y puede coincidir con `codigo`. Poné cada uno en la columna "
    "donde figura y null en la que esté vacía: no copies `codigo` para "
    "rellenar la otra.\n"
    "- `neto` es la base gravada: la suma de los items ya descontado el "
    "descuento global.\n"
    "- `iva_incluido` es true cuando los precios unitarios ya traen el IVA "
    "adentro (típico de factura B o C) y false cuando no (factura A, que "
    "discrimina el IVA).\n"
    "- TRANSPORTE, ACARREO o VIENEN es lo que se arrastra hacia la hoja "
    "siguiente. NO es un item y NO es el total: ignoralo por completo. Si el "
    "recuadro de totales de esta hoja sólo tiene eso, todos los campos de "
    "`totales` van en null.\n"
    "- Si la tabla de productos de esta hoja está vacía, devolvé `items` como "
    "lista vacía. Es una respuesta válida: no copies items de otra parte de la "
    "hoja ni los inventes.\n"
    "- Si el recuadro de totales de esta hoja está vacío, todos sus campos van "
    "en null. Sólo la última hoja suele traer los totales de verdad.\n"
    "\n"
    "Campos de cada item: {campos_item}.\n"
    "Campos de totales: {campos_totales}.\n"
    "\n"
    "Respondé SOLO con un objeto JSON de la forma "
    '{{"items": [<item>, ...], "totales": {{<campos de totales>}}, '
    '"hoja": <n o null>, "de_hojas": <n o null>}}, '
    "sin markdown y sin explicación."
).format(campos_item=", ".join(CAMPOS_ITEM),
         campos_totales=", ".join(ESQUEMA["totales"]))
