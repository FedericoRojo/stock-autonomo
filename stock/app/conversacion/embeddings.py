"""embeddings.py — texto → vector, con el modelo de embeddings de NVIDIA.

    from app.conversacion.embeddings import embeber, texto_producto, literal
    embeber(["algo para alumbrar"], tipo="query")   # → [[0.01, ...]]

Etapa 1.2 del plan de búsqueda conversacional. Es lo que hace que "algo para
alumbrar" encuentre la linterna sin compartir una palabra.

El modelo es `nvidia/nemotron-3-embed-1b` (julio 2026, 34 idiomas con
español, 2048 dimensiones) por la misma API y la misma `NVIDIA_API_KEY` que el
resto; `MODELO_EMBEDDINGS` en el entorno lo cambia. El elegido primero era
`llama-nemotron-embed-1b-v2`, pero la API lo dio de baja el 2026-08-25 (410
Gone), igual que `bge-m3`; al 2026-09-30 éste era el único que respondía. Distingue dos lados: `passage` para
lo que se indexa (los productos) y `query` para lo que se busca. Mezclarlos
funciona, pero peor, así que el tipo es obligatorio.

Caché: cada (modelo, tipo, texto) se pide una sola vez y queda en
`data/embeddings/`. Un producto que no cambió no se vuelve a pagar, y una
corrida de medición repetida no hace llamadas.

`openai` se importa adentro de la llamada, como en `enriquecer`: importar esto
no exige el SDK ni la key, y las funciones puras se testean sin red.

`completar_catalogo()` escribe los vectores en `producto.embedding`. La llaman
`scripts/embeddings.py` y el endpoint de confirmar, después de que una factura
crea productos nuevos.
"""

from __future__ import annotations

import hashlib
import json
import os
import time

from ..base.db import transaccion
from ..base.entorno import DIR_DATOS  # noqa: I001

from api import get_client

__all__ = ["MODELO_EMBEDDINGS", "embeber", "texto_producto", "literal",
           "completar_catalogo"]

MODELO_EMBEDDINGS = os.environ.get("MODELO_EMBEDDINGS", "nvidia/nemotron-3-embed-1b")
DIR_CACHE = DIR_DATOS / "embeddings"
TIPOS = ("passage", "query")
LOTE = 32


def texto_producto(nombre: str, tipo: str | None = None, marca: str | None = None,
                   alias: list[str] | None = None) -> str:
    """Lo que se embebe de un producto: nombre, tipo, marca y alias, en ese
    orden y separados por ` · `. El tipo va porque el nombre de factura suele
    no decirlo en palabras de cliente ("ALB. NEW 15X22X200" → álbum de fotos)."""
    partes = [nombre, tipo, marca, *(alias or [])]
    return " · ".join(p.strip() for p in partes if p and p.strip())


def literal(vector: list[float]) -> str:
    """El vector como lo acepta pgvector en un parámetro: `'[0.1,0.2]'`. Así no
    hace falta el paquete `pgvector` de Python: se castea con `::vector`."""
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def _ruta(texto: str, tipo: str, modelo: str):
    h = hashlib.sha1(texto.encode("utf-8")).hexdigest()[:20]
    return DIR_CACHE / modelo.replace("/", "_") / tipo / f"{h}.json"


def _pedir(textos: list[str], tipo: str, modelo: str, reintentos: int = 3) -> list[list[float]]:
    import openai

    cliente = get_client().with_options(timeout=120, max_retries=0)
    for intento in range(1, reintentos + 2):
        try:
            r = cliente.embeddings.create(
                model=modelo, input=textos, encoding_format="float",
                extra_body={"input_type": tipo, "truncate": "END"})
            return [d.embedding for d in sorted(r.data, key=lambda d: d.index)]
        except (openai.APIStatusError, openai.APIConnectionError) as e:
            codigo = getattr(e, "status_code", None)
            if intento > reintentos or (codigo is not None and codigo < 500 and codigo != 429):
                raise
            time.sleep(5 * intento ** 2)
    raise AssertionError("inalcanzable")


def embeber(textos: list[str], tipo: str, modelo: str = MODELO_EMBEDDINGS) -> list[list[float]]:
    """Los vectores de `textos`, en el mismo orden. Del caché lo que ya está."""
    if tipo not in TIPOS:
        raise ValueError(f"tipo tiene que ser uno de {TIPOS}, no {tipo!r}")
    vectores: dict[str, list[float]] = {}
    faltan = []
    for t in dict.fromkeys(textos):
        ruta = _ruta(t, tipo, modelo)
        if ruta.exists():
            vectores[t] = json.loads(ruta.read_text(encoding="utf-8"))["vector"]
        else:
            faltan.append(t)
    for i in range(0, len(faltan), LOTE):
        lote = faltan[i:i + LOTE]
        for t, v in zip(lote, _pedir(lote, tipo, modelo)):
            ruta = _ruta(t, tipo, modelo)
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(json.dumps({"texto": t, "vector": v}), encoding="utf-8")
            vectores[t] = v
    return [vectores[t] for t in textos]


def completar_catalogo(todos: bool = False, cx=None) -> int:
    """Escribe `producto.embedding` y devuelve cuántos productos escribió.

    Sin `todos`, sólo los que no tienen embedding o lo tienen de otro modelo:
    los que `confirmar()` acaba de crear, y los que quedaron de una corrida
    que falló. Con `todos`, el catálogo entero (del caché si el texto no cambió).
    """
    donde = "" if todos else ("WHERE embedding IS NULL "
                              "OR embedding_modelo IS DISTINCT FROM %(modelo)s")
    with transaccion(cx) as cx:
        productos = cx.execute(
            f"SELECT id, nombre, tipo, marca, alias_texto FROM producto {donde} "
            f"ORDER BY id", {"modelo": MODELO_EMBEDDINGS}).fetchall()
        if not productos:
            return 0
        textos = [texto_producto(p["nombre"], p["tipo"], p["marca"], p["alias_texto"])
                  for p in productos]
        vectores = embeber(textos, tipo="passage")
        for producto, vector in zip(productos, vectores):
            cx.execute("UPDATE producto SET embedding = %s::vector, "
                       "embedding_modelo = %s WHERE id = %s",
                       (literal(vector), MODELO_EMBEDDINGS, producto["id"]))
    return len(productos)
