"""valores.py — un valor crudo → un valor comparable.

Acá vive el único trabajo de normalización que el esquema canónico hace sobre
los valores: números, fechas y CUIT. Nada más. Comparar con tolerancia
—mayúsculas, acentos, espacios— es trabajo de `evaluacion.py`, no de este
módulo: el documento canónico guarda los valores lo más cerca posible de la
fuente.

Le entra lo que devuelve un JSON cargado a mano o lo que devuelve el OCR, y le
sale un `float`, un `str` o `None`. No sabe de facturas, de columnas ni de
coordenadas; por eso lo pueden usar las dos ramas del proyecto sin conocerse
entre sí: la del ground truth (`ground_truth.py`) y la del pipeline
(`items.py`).

Depende de `texto.py` y no al revés: `texto` son primitivas de comparación que
destruyen información a propósito, y acá se usa la única que no lo hace
(`colapsar_espacios`). Un valor que se va a guardar en el documento no puede
pasar por `clave()`.

La convención de nombres es la del resto del repo (`items_a_dataframe`,
`desde_ground_truth`): `a_<tipo>` es una conversión.
"""

from __future__ import annotations

import re

from texto import colapsar_espacios

__all__ = ["a_texto", "a_numero", "a_fecha", "a_cuit", "a_numero_suelto"]


def a_texto(v):
    """Texto limpio, o None si está vacío. No toca mayúsculas ni acentos."""
    if v is None:
        return None
    return colapsar_espacios(v) or None


# ---------------------------------------------------------------- números ---

# Adornos que el OCR arrastra pegados al número y no cambian su valor.
_ADORNOS = str.maketrans("", "", "%$ ")

# Un único separador agrupando exactamente tres dígitos: '1.234' son mil
# doscientos treinta y cuatro, no uno con doscientos treinta y cuatro
# milésimos. Es la única excepción a "el último separador es el decimal".
_MILES = re.compile(r"^-?\d{1,3}[.,]\d{3}$")

# Dos separadores pegados: '2,89..' o '3.,265.52'. La regla del último separador
# los parsearía igual —'2,89..' daría 289.0— y ese es exactamente el error
# silencioso de dos órdenes de magnitud contra el que existe este módulo: el
# valor impreso era 2,89. Un separador duplicado no dice dónde está la coma, dice
# que el OCR leyó mal ese número, y devolver None es lo honesto.
_PEGADOS = re.compile(r"[.,]{2}")


def _con_punto_decimal(s: str) -> str:
    """Reescribe los separadores de `s` dejando un solo '.' decimal.

    La regla es una sola: el ÚLTIMO separador que aparece es el decimal y
    todos los anteriores son de miles, sin importar si son puntos o comas ni
    si están mezclados. La excepción es la de `_MILES`.

        '5.829,97'  → '5829.97'      dos separadores distintos
        '5,829.97'  → '5829.97'      los mismos, dados vuelta
        '17,311,55' → '17311.55'     el mismo carácter repetido
        '450,00'    → '450.00'       uno solo, no agrupa de a tres
        '1.234'     → '1234'         uno solo, sí agrupa: es de miles

    Cuenta con que `s` no trae separadores pegados: eso lo descarta `a_numero`
    antes de llegar acá.
    """
    separadores = [c for c in s if c in ".,"]
    if not separadores:
        return s
    if len(separadores) == 1 and _MILES.match(s):
        return s.replace(separadores[0], "")
    entera, _, decimales = s.rpartition(separadores[-1])
    return entera.replace(".", "").replace(",", "") + "." + decimales


def a_numero(v):
    """Número → float, sin asumir cuál separador es el decimal.

    La primera versión asumía que si había coma, la coma era el decimal
    (formato argentino). Se cayó con el corpus real: la factura6 imprime
    `5.829,97` y PaddleOCR lo transcribe como `5,829.97`, con los dos
    separadores dados vuelta. Con la regla vieja eso daba 5.82997 — un número
    perfectamente válido, mil veces más chico, que no rompe nada y no se nota
    hasta que lo comparás contra el ground truth.

    Lo mismo pasa cuando el separador repetido es el MISMO carácter:
    `17,311,55` (factura1, debería ser `17.311,55`) o `3.742.45` (debería ser
    `3.742,45`) son casos donde el OCR imprime el separador de miles y el
    decimal con el mismo glifo.

    La regla que sí funciona con los tres casos está en `_con_punto_decimal`.

    Lo que NO se rescata es un número con dos separadores pegados ('2,89..'):
    ahí la lectura del OCR ya está rota y cualquier interpretación inventa un
    valor. Ver `_PEGADOS`.

    Lección para la tesis: el formato numérico que sale del OCR no es el que
    está impreso en el papel, y un parser que confía en la convención local
    produce errores silenciosos de tres órdenes de magnitud.
    """
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)

    s = str(v).translate(_ADORNOS).strip()
    if not s or _PEGADOS.search(s):
        return None
    try:
        return float(_con_punto_decimal(s))
    except ValueError:
        return None


def a_numero_suelto(texto: str):
    """Como `a_numero`, pero rescata el número cuando viene con texto pegado.

    El OCR une celdas vecinas cada tanto: en factura5 la cantidad y la unidad
    salen como una sola caja, '5,0000 U'. Devolver None ahí es perder un dato
    que está entero y a la vista. Se prueba el texto completo y, si no parsea,
    el primer token que sí lo haga. 'DESPACHO: S/FACT102141' sigue dando None,
    que es lo correcto.
    """
    v = a_numero(texto)
    if v is not None or not texto:
        return v
    for token in str(texto).split():
        v = a_numero(token)
        if v is not None:
            return v
    return None


# ------------------------------------------------------ fechas y CUIT ---

_RE_FECHA = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$")


def a_fecha(v):
    """Fecha → DD/MM/AAAA. Deja pasar cualquier cosa que no reconozca."""
    s = a_texto(v)
    if not s:
        return None
    m = _RE_FECHA.match(s)
    if not m:
        return s                      # "02/2012", "11/11/96" parcial, etc.
    d, mes, a = m.groups()
    return f"{int(d):02d}/{int(mes):02d}/{a}"


def a_cuit(v):
    """CUIT → 99-99999999-9. Unifica '20123456786' con '20-12345678-6'."""
    s = a_texto(v)
    if not s:
        return None
    d = re.sub(r"\D", "", s)
    return f"{d[:2]}-{d[2:10]}-{d[10]}" if len(d) == 11 else s
