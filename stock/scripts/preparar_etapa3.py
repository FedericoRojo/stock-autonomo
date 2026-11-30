"""preparar_etapa3.py — las tablas del registro y el stock, sin reset.

    python -m scripts.preparar_etapa3

Etapa 3.2 del plan de búsqueda conversacional. La base tiene datos cargados a
mano que no están en ningún seed, así que `scripts.db reset` no es opción, y
`schema.sql` sólo se aplica con reset. Esto hace, en una transacción:

    1. las tablas `conversacion` y `turno`, leídas de `schema.sql` (el bloque
       entre `-- >>> etapa 3` y `-- <<< etapa 3`) y aplicadas con IF NOT
       EXISTS: una sola definición, la del esquema;
    2. `stock = 10` en todo producto con `stock = 0`, salvo los agotados de
       `imagenes/casos_simulador.json` (55 y 57), que quedan en 0 para medir
       "agotado". Decidido el 02/10/2026: el sembrado deja todo en 0 y, sin
       esto, cualquier respuesta saldría "agotado".

Imprime los conteos de antes y de después. Correrlo dos veces no cambia nada, y
después de un reset con `scripts.catalogo` hay que volver a correrlo: el 10 no
está en el esquema (`DEFAULT 0`). Los productos que pasan a 10 dejan de cerrar
contra sus renglones de factura; es un supuesto de la evaluación.

Sin respaldo, decidido el 02/10/2026: la base se va a borrar y recargar entera.
"""

from __future__ import annotations

import json
import re
import sys

from app.base.db import SinBaseDeDatos, conexion
from scripts.catalogo import DIR_IMAGENES
from scripts.db import RUTA_ESQUEMA

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUTA_CASOS = DIR_IMAGENES / "casos_simulador.json"
STOCK_INICIAL = 10
INICIO, FIN = "-- >>> etapa 3", "-- <<< etapa 3"

_CONTEOS = """
SELECT count(*) FILTER (WHERE stock = 0) AS en_cero,
       count(*) FILTER (WHERE stock > 0) AS con_stock,
       coalesce(sum(stock), 0)           AS total
FROM producto"""


def ddl_etapa3(esquema: str | None = None) -> str:
    """El bloque de la etapa 3 de `schema.sql`, con IF NOT EXISTS en cada CREATE."""
    texto = RUTA_ESQUEMA.read_text(encoding="utf-8") if esquema is None else esquema
    if texto.count(INICIO) != 1 or texto.count(FIN) != 1:
        raise ValueError(f"schema.sql tiene que traer una vez «{INICIO}» y «{FIN}»")
    bloque = texto[texto.index(INICIO):texto.index(FIN)]
    return re.sub(r"CREATE (TABLE|INDEX) (?!IF NOT EXISTS)", r"CREATE \1 IF NOT EXISTS ", bloque)


def agotados(ruta=RUTA_CASOS) -> list[int]:
    """Los `producto_id` marcados `agotado` en los casos del simulador."""
    casos = json.loads(ruta.read_text(encoding="utf-8"))
    return sorted({o["producto_id"] for c in casos for o in c["objetivos"]
                   if o["agotado"] and o["producto_id"] is not None})


def _imprimir(titulo: str, c: dict) -> None:
    print(f"  {titulo:<8} en 0: {c['en_cero']:>3}   con stock: {c['con_stock']:>3}   "
          f"stock total: {c['total']}")


def main(argv: list[str]) -> int:
    if argv:
        print("uso: python -m scripts.preparar_etapa3")
        return 2
    ids_agotados = agotados()
    try:
        with conexion() as cx:
            antes = cx.execute(_CONTEOS).fetchone()
            cx.execute(ddl_etapa3())
            con_stock = cx.execute(
                "SELECT id, stock FROM producto WHERE id = ANY(%s) AND stock > 0",
                (ids_agotados,)).fetchall()
            pasan = cx.execute(
                "UPDATE producto SET stock = %s, actualizado = now() "
                "WHERE stock = 0 AND id <> ALL(%s)",
                (STOCK_INICIAL, ids_agotados)).rowcount
            despues = cx.execute(_CONTEOS).fetchone()
            tablas = [f["tablename"] for f in cx.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename IN ('conversacion', 'turno') ORDER BY tablename").fetchall()]
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1

    print(f"tablas: {', '.join(tablas)}")
    print(f"stock: {pasan} productos pasan de 0 a {STOCK_INICIAL}; "
          f"agotados {ids_agotados} quedan en 0")
    for f in con_stock:
        print(f"  AVISO: el agotado {f['id']} tiene stock {f['stock']}; no se tocó")
    _imprimir("antes", antes)
    _imprimir("después", despues)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
