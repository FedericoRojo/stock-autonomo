"""perturbaciones.py — cómo la realidad daña una descripción, en funciones.

Las usan dos cosas: la suite de positivos sintéticos (`tests/test_buscar.py`)
y el banco (`scripts/banco.py`), y tienen que ser LAS MISMAS para que el
recall que reporta el banco sea comparable con el de los tests. Por eso viven
acá y no en el test.

Cada una toma el nombre de un producto y devuelve la consulta dañada. Son
deterministas: la misma entrada da siempre la misma salida, y el banco tiene
que ser reproducible.

    truncar_70        corte a ancho de columna, a mitad de token. 22 de los 68
                      nombres del ground truth vienen así de fábrica.
    sin_ultimo_token  lo último que se pierde en un corte
    compacto          `X 250 GRS.` → `X250GRS`: el espacio y el punto que el
                      modelo saca
    minusculas        otro proveedor, otra grafía
    typo              una letra mal leída
    plural            `ADHESIVO` → `ADHESIVOS`, para ejercitar el stemming
    combinada         truncar_70 + compacto + minúsculas, todo junto

Cambios de identidad
--------------------
`CAMBIOS` es la otra mitad y va aparte a propósito. Una perturbación daña el
texto sin cambiar de qué producto se habla; un cambio produce el nombre de OTRO
producto —una variante que el catálogo no tiene— y el original pasa a ser el
candidato que NO hay que confirmar. Mezclados en `PERTURBACIONES`, la suite de
positivos y el banco contarían como acierto justamente el error que se quiere
medir.

    cambiar_color     el primer color del nombre por otro (`GRIS` → `CELESTE`)
    cambiar_numero    el primer número multiplicado (`250` → `500`)

Los dos toman un `salto` para que `scripts.evaluar` pueda esquivar colisiones:
si `250` → `500` cae justo sobre un producto que existe, se prueba el salto
siguiente. La lista de colores es conocimiento de la PRUEBA, no del sistema:
`app/catalogo/normalizar.py` sigue sin diccionarios del rubro.
"""

from __future__ import annotations

import re
from decimal import Decimal

__all__ = ["CAMBIOS", "COLORES", "PERTURBACIONES", "cambiar_color",
           "cambiar_numero"]


def truncar_70(s: str) -> str:
    return s[:max(1, int(len(s) * 0.7))]


def sin_ultimo_token(s: str) -> str:
    return s.rsplit(" ", 1)[0]


def compacto(s: str) -> str:
    return re.sub(r"\s+(?=\d)|(?<=\d)\s+", "", s).replace(".", "")


def minusculas(s: str) -> str:
    return re.sub(r"[().,/-]", " ", s.lower())


def typo(s: str) -> str:
    i = len(s) // 2
    while i < len(s) and not s[i].isalpha():
        i += 1
    if i >= len(s):
        return s
    return s[:i] + ("z" if s[i].lower() != "z" else "x") + s[i + 1:]


def plural(s: str) -> str:
    m = re.match(r"([A-Za-z]+)(.*)", s)
    if not m or m.group(1).lower().endswith("s"):
        return s
    return m.group(1) + "S" + m.group(2)


PERTURBACIONES = {
    "identidad": lambda s: s,
    "truncar_70": truncar_70,
    "sin_ultimo_token": sin_ultimo_token,
    "compacto": compacto,
    "minusculas": minusculas,
    "typo": typo,
    "plural": plural,
    "combinada": lambda s: minusculas(compacto(truncar_70(s))),
}


# ---------------------------------------------------------------------------
# cambios de identidad
# ---------------------------------------------------------------------------

COLORES = ["AZUL", "ROJO", "NEGRO", "BLANCO", "VERDE", "AMARILLO", "VIOLETA",
           "NARANJA", "ROSA", "GRIS", "CELESTE", "MARRON"]

# Forma escrita → (posición en COLORES, femenino). Sólo los terminados en -O
# tienen forma femenina; los demás son invariables.
_FORMAS = {}
for _i, _c in enumerate(COLORES):
    _FORMAS[_c] = (_i, False)
    if _c.endswith("O"):
        _FORMAS[_c[:-1] + "A"] = (_i, True)
_COLOR = re.compile(r"\b(" + "|".join(sorted(_FORMAS, key=len, reverse=True))
                    + r")\b", re.IGNORECASE)


def _como(modelo: str, s: str) -> str:
    """`s` con las mayúsculas de `modelo`: AZUL, azul o Azul."""
    if modelo.isupper():
        return s.upper()
    if modelo.islower():
        return s.lower()
    return s.capitalize()


def cambiar_color(s: str, salto: int = 1) -> str:
    """El primer color de `s` por el que está `salto` lugares más adelante.

        'BOLIGRAFO TRAMA ONO GRIS RT 1 MM TINTA NEGRA' → '... ONO CELESTE RT ...'
        'TINTA NEGRA'                                  → 'TINTA BLANCA'

    Conserva el género cuando el color de destino lo tiene. Sin colores,
    devuelve `s` tal cual: quien llama descarta el caso.
    """
    m = _COLOR.search(s)
    if not m:
        return s
    i, fem = _FORMAS[m.group().upper()]
    nuevo = COLORES[(i + salto) % len(COLORES)]
    if fem and nuevo.endswith("O"):
        nuevo = nuevo[:-1] + "A"
    return s[:m.start()] + _como(m.group(), nuevo) + s[m.end():]


_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def cambiar_numero(s: str, salto: int = 1) -> str:
    """El primer número de `s` multiplicado por `salto + 1`.

        'ADHESIVO VINILICO STA X 250 GRS.' → '... X 500 GRS.'  (salto=1)
                                           → '... X 750 GRS.'  (salto=2)
        'ETIQUETA ... 12 X 21,4 MM'        → 'ETIQUETA ... 24 X 21,4 MM'

    Respeta el separador decimal original. Sin números, devuelve `s`.
    """
    m = _NUM.search(s)
    if not m:
        return s
    txt = m.group()
    sep = "," if "," in txt else "."
    valor = Decimal(txt.replace(",", ".")) * (salto + 1)
    nuevo = format(valor.normalize(), "f").replace(".", sep)
    return s[:m.start()] + nuevo + s[m.end():]


CAMBIOS = {
    "color": cambiar_color,
    "numero": cambiar_numero,
}
