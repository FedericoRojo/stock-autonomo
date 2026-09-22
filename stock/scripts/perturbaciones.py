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
"""

from __future__ import annotations

import re

__all__ = ["PERTURBACIONES"]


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
