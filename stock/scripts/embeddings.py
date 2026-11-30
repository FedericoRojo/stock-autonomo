"""embeddings.py — completa `producto.embedding` en el catálogo.

    python -m scripts.embeddings          los que no tienen, o son de otro modelo
    python -m scripts.embeddings --todos  todos de nuevo (del caché si no cambiaron)

Etapa 1.2 del plan de búsqueda conversacional. Se corre después de sembrar el
catálogo (`scripts.catalogo`). Los productos que crea `confirmar()` los embebe
el endpoint de confirmar, después de responder; si esa llamada falla quedan sin
embedding, la búsqueda por embeddings no los ve (la léxica sí), y esto los
completa.

El texto de cada producto es `texto_producto()` de `app/conversacion/embeddings.py` (nombre,
tipo, marca y alias), así que después de cambiar alias hay que correr esto de
nuevo: el caché es por texto, y un texto nuevo es un pedido nuevo.
"""

from __future__ import annotations

import sys

from app.base.db import SinBaseDeDatos
from app.conversacion.embeddings import MODELO_EMBEDDINGS, completar_catalogo

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str]) -> int:
    if argv not in ([], ["--todos"]):
        print("uso: python -m scripts.embeddings [--todos]")
        return 2
    try:
        escritos = completar_catalogo(todos=bool(argv))
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1
    if not escritos:
        print("nada que hacer: todos tienen embedding de este modelo")
        return 0
    print(f"{escritos} productos con embedding de {MODELO_EMBEDDINGS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
