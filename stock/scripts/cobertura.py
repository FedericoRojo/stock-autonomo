"""cobertura.py — ¿qué tan llenos están los atributos del catálogo, y alcanzan?

    python -m scripts.cobertura

Es la etapa 0.1 del plan de búsqueda conversacional. Contesta dos preguntas
antes de diseñar preguntas aclaratorias sobre atributos:

  cobertura   % de productos con cada columna de atributos cargada, en total y
              por rubro. Una pregunta por `color` sólo separa candidatos que
              tienen `color`: si la columna está vacía, preguntar no sirve.
  hermanas    para cada familia de hermanas de la anotación (mismo tipo, marca
              y línea: `grupos()` de `scripts/evaluar.py`), si las columnas de
              la base alcanzan para distinguirlas entre sí. Cuando no, qué
              atributo de la anotación las separa (`eje()`): es el atributo
              que falta en la base para poder preguntar por él.

El rubro sale de la ANOTACIÓN (`imagenes/anotacion_productos.json`) cruzada con
`imagenes/rubros.json`, no de `producto.tipo`: el tipo de la base lo escribió
el seed de atributos con otras reglas ("pila" y no "pila AAA") y no siempre
está en `rubros.json`. Un producto sin anotar cae en "sin anotar".

Sólo lectura, como `scripts.evaluar`: no toca la base.
"""

from __future__ import annotations

import sys
from collections import defaultdict

from app.base.db import SinBaseDeDatos, conexion
from scripts.evaluar import cargar_anotacion, cargar_rubros, eje, grupos

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# columna → expresión SQL que dice si está cargada. `alias_texto` es un array
# con default '{}': vacío cuenta como no cargado.
COLUMNAS = {
    "tipo":           "tipo IS NOT NULL",
    "marca":          "marca IS NOT NULL",
    "color":          "color IS NOT NULL",
    "contenido":      "contenido_valor IS NOT NULL",
    "categoria":      "categoria IS NOT NULL",
    "alias_texto":    "cardinality(alias_texto) > 0",
    "texto_busqueda": "texto_busqueda IS NOT NULL",
}

# Lo que la base guarda de un producto y podría usarse para preguntar.
_DISTINGUEN = ("tipo", "marca", "color", "contenido_valor", "contenido_unidad")

# Los booleanos van como `tiene_<columna>`: con el nombre pelado, `AS color`
# pisaría en el dict de la fila al `color` real que usa `hermanas()`.
_SQL = ("SELECT nombre, " + ", ".join(_DISTINGUEN) + ", "
        + ", ".join(f"({e}) AS tiene_{c}" for c, e in COLUMNAS.items())
        + " FROM producto ORDER BY id")


def _pct(n: int, total: int) -> str:
    return f"{n / total:6.1%}" if total else "   -  "


def cobertura(filas: list[dict], rubro_de: dict[str, str]) -> None:
    por_rubro = defaultdict(list)
    for f in filas:
        por_rubro[rubro_de.get(f["nombre"], "sin anotar")].append(f)

    ancho = max(len(r) for r in [*por_rubro, "total"])
    print(f"{'rubro':<{ancho}}  {'n':>3}  " + "  ".join(f"{c:>14}" for c in COLUMNAS))
    for rubro, fs in [*sorted(por_rubro.items()), ("total", filas)]:
        celdas = "  ".join(f"{_pct(sum(f[f'tiene_{c}'] for f in fs), len(fs)):>14}"
                           for c in COLUMNAS)
        print(f"{rubro:<{ancho}}  {len(fs):>3}  {celdas}")


def hermanas(filas: list[dict], anotacion: list[dict]) -> None:
    en_base = {f["nombre"]: tuple(f[c] for c in _DISTINGUEN) for f in filas}
    por_nombre = {a["nombre"]: a for a in anotacion}
    herm, _ = grupos(anotacion)
    familias = sorted({frozenset({n, *hs}) for n, hs in herm.items()},
                      key=lambda fam: (por_nombre[min(fam)]["tipo"], min(fam)))

    print(f"\n{'familia':<34} {'n':>2}  {'¿la base las distingue?':<24} eje en la anotación")
    separables = 0
    for fam in familias:
        miembros = sorted(fam)
        valores = [en_base.get(n) for n in miembros]
        ok = None not in valores and len(set(valores)) == len(valores)
        separables += ok
        a = por_nombre[miembros[0]]
        nombre = " ".join(filter(None, [a["tipo"], a["marca"], a["linea"]]))
        otros = [por_nombre[n] for n in miembros[1:]]
        print(f"{nombre[:34]:<34} {len(fam):>2}  {'sí' if ok else 'no':<24} {eje(a, *otros)}")
    print(f"\n{separables} de {len(familias)} familias se distinguen con las "
          f"columnas de la base ({', '.join(_DISTINGUEN)})")


def main(argv: list[str]) -> int:
    if argv:
        print("uso: python -m scripts.cobertura")
        return 1
    try:
        anotacion, rubros = cargar_anotacion(), cargar_rubros()
    except FileNotFoundError as e:
        print(f"falta la anotación: {e.filename}")
        return 1
    rubro_de = {a["nombre"]: rubros.get(a["tipo"], "sin rubro") for a in anotacion}

    try:
        with conexion() as cx:
            cx.read_only = True
            filas = cx.execute(_SQL).fetchall()
            cx.rollback()
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1
    if not filas:
        print("catálogo vacío: `python -m scripts.catalogo`")
        return 1

    print(f"catálogo={len(filas)} productos\n")
    cobertura(filas, rubro_de)
    hermanas(filas, anotacion)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
