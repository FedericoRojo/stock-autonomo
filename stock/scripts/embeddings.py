"""embeddings.py — completa `producto.embedding` en el catálogo.

    python -m scripts.embeddings          los que no tienen, o son de otro modelo
    python -m scripts.embeddings --todos  todos de nuevo (del caché si no cambiaron)

Etapa 1.2 del plan de búsqueda conversacional. Se corre después de sembrar el
catálogo (`scripts.catalogo`): los productos que crea `confirmar()` quedan sin
embedding hasta la próxima corrida. Automatizarlo es para más adelante; hoy la
búsqueda por embeddings simplemente no los ve, y la léxica sí.

El texto de cada producto es `texto_producto()` de `app/conversacion/embeddings.py` (nombre,
tipo, marca y alias), así que después de cambiar alias hay que correr esto de
nuevo: el caché es por texto, y un texto nuevo es un pedido nuevo.
"""

from __future__ import annotations

import sys

from app.base.db import SinBaseDeDatos, conexion
from app.conversacion.embeddings import MODELO_EMBEDDINGS, embeber, literal, texto_producto

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str]) -> int:
    if argv not in ([], ["--todos"]):
        print("uso: python -m scripts.embeddings [--todos]")
        return 2
    donde = "" if argv else ("WHERE embedding IS NULL "
                             "OR embedding_modelo IS DISTINCT FROM %(modelo)s")
    try:
        with conexion() as cx:
            filas = cx.execute(
                f"SELECT id, nombre, tipo, marca, alias_texto FROM producto {donde} "
                f"ORDER BY id", {"modelo": MODELO_EMBEDDINGS}).fetchall()
            if not filas:
                print("nada que hacer: todos tienen embedding de este modelo")
                return 0
            textos = [texto_producto(f["nombre"], f["tipo"], f["marca"], f["alias_texto"])
                      for f in filas]
            vectores = embeber(textos, tipo="passage")
            for f, v in zip(filas, vectores):
                cx.execute("UPDATE producto SET embedding = %s::vector, "
                           "embedding_modelo = %s WHERE id = %s",
                           (literal(v), MODELO_EMBEDDINGS, f["id"]))
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1
    print(f"{len(filas)} productos con embedding de {MODELO_EMBEDDINGS} "
          f"({len(vectores[0])} dimensiones)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
