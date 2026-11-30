"""buscar.py — probar la búsqueda a mano, sin levantar el server.

    python -m scripts.buscar "adhesivo vinilico x250 grs"
    python -m scripts.buscar -k 10 "cinta 20 mm"
    python -m scripts.buscar --proveedor 1 --codigo 1335487 "lo que sea"

Imprime los candidatos con sus señales, que es lo que hay que mirar para
entender por qué uno quedó arriba de otro. `via` dice por qué puertas entró:
trigramas, full-text, o el alias exacto del paso 1.
"""

from __future__ import annotations

import argparse
import sys

from app.catalogo.buscar import PESOS, buscar
from app.base.db import SinBaseDeDatos

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _fmt(x) -> str:
    return "  -  " if x is None else f"{x:5.3f}"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.buscar")
    ap.add_argument("consulta")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--proveedor", type=int)
    ap.add_argument("--codigo")
    a = ap.parse_args(argv)

    try:
        r = buscar(a.consulta, proveedor_id=a.proveedor, codigo=a.codigo, k=a.k)
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1

    print(f"pesos: {PESOS}   via_alias: {r['via_alias']}")
    print(f"{'#':>2} {'id':>4}  {'score':>5}  {'trgm':>5}  {'fts':>5}  {'num':>5}  "
          f"{'via':<14} nombre")
    for c in r["candidatos"]:
        print(f"{c['rank']:>2} {c['producto_id']:>4}  {_fmt(c['score'])}  "
              f"{_fmt(c['trgm'])}  {_fmt(c['fts'])}  {_fmt(c['jaccard_num'])}  "
              f"{'+'.join(c['via']):<14} {c['nombre']}")
    if not r["candidatos"]:
        print("(sin candidatos)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
