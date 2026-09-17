"""texto.py — primitivas de comparación de texto.

Acá vive lo que no sabe nada del dominio: ni de facturas, ni de columnas, ni
de OCR. Sólo cómo dejar dos strings en una forma en la que compararlos
signifique algo.

Es el módulo más abajo de todos: no importa nada del proyecto, y lo importan
tanto la capa de encabezados como la de normalización de valores y la de
comparación contra el ground truth.

Las tres funciones son el mismo gesto con distinta intensidad, y esa escala es
la razón de que estén juntas: `colapsar_espacios` sólo ordena los blancos y no
pierde nada, `sin_acentos` tira los diacríticos, `clave` tira todo lo que no
sea letra o dígito. Cuanto más abajo en la lista, más agresiva la función y
menos sirve lo que devuelve para otra cosa que no sea comparar.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["colapsar_espacios", "sin_acentos", "clave"]


def colapsar_espacios(s) -> str:
    """Un solo espacio entre palabras, ninguno en los bordes.

    El OCR parte y pega las cajas con espacios de más, y los saltos de línea
    entran en los valores que se copian a mano en el ground truth. Es la única
    de las tres que no destruye información: 'Papel   A4\n' → 'Papel A4' se
    puede seguir mostrando en pantalla, y por eso es la que usa `a_texto` para
    guardar en el documento canónico.
    """
    return re.sub(r"\s+", " ", str(s)).strip()


def sin_acentos(s: str) -> str:
    """Saca los diacríticos: 'Código' → 'Codigo', 'Descripción' → 'Descripcion'.

    Descompone cada carácter en su forma base + marca (NFD) y tira las marcas
    (categoría Unicode 'Mn' = Mark, nonspacing). Es más robusto que una tabla
    de reemplazos á→a: funciona con la diéresis, la tilde de la ñ y cualquier
    otro diacrítico que aparezca, incluidos los que el OCR inventa.
    """
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def clave(k) -> str:
    """Clave comparable: minúsculas, sin acentos, sin separadores.

        'Cód. Barras'  → 'codbarras'
        '% Bonif.'     → 'bonif'
        'P. Unit.'     → 'punit'
        'PRECIO UNIT.' → 'preciounit'

    Sin esta normalización, cada tabla de alias tendría que enumerar todas las
    variantes de mayúsculas, acentos y puntuación de cada nombre. Con ella,
    cada nombre se escribe una sola vez y en una sola forma.

    OJO: borra el '%'. Si un criterio depende de ese signo — y hay uno, en
    `puntaje_columna` — tiene que mirar el texto crudo, no la clave.
    """
    return re.sub(r"[^a-z0-9]", "", sin_acentos(str(k)).lower())
