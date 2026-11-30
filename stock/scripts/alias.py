"""alias.py — proponer los nombres coloquiales de cada producto del catálogo.

    python -m scripts.alias              escribe imagenes/alias_catalogo.json
    python -m scripts.alias --forzar     lo reescribe aunque exista (pierde la revisión)

Etapa 1.1 del plan de búsqueda conversacional. `alias_texto` es, del lado del
cliente, lo que `alias` es del lado del proveedor: el nombre con el que alguien
pide un producto y que el nombre de factura no dice ("plasticola" para
`ADHESIVO VINILICO STA X 250 GRS.`). Entra a `texto_busqueda` y de ahí al
full-text y al embedding.

Lo propone el LLM y lo confirma un humano: este script escribe la propuesta y
la revisión se hace a mano sobre el JSON, como con `atributos_catalogo.json`.
Por eso NO pisa un archivo que ya existe: tendría la revisión adentro.

**El modelo ve sólo el producto** —nombre, tipo y marca— y nunca
`imagenes/consultas_cliente.json`. Los ejemplos del prompt tampoco son
productos del catálogo ni usan palabras de esas consultas. Si los alias se
escribieran mirando las consultas, "plasticola" acertaría por construcción y la
medición de la etapa 1 no diría nada.

La entrada sale de `imagenes/atributos_catalogo.json` (descripción, tipo y
marca, revisados a mano), no de la base: proponer no necesita el catálogo
sembrado ni Docker.

Lotes
-----
Como `app/facturas/enriquecer.py`: 10 productos por llamada, cada uno con su `id`. Un id
vale si vuelve exactamente una vez; los que no, se piden de a uno. La respuesta
cruda de cada llamada queda en `data/alias/crudo/`, con el prompt en la clave:
cambiar las reglas no reusa respuestas viejas.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# `.entorno` antes que `api`, por el mismo motivo que en `app/facturas/enriquecer.py`.
from app.base.entorno import DIR_DATOS  # noqa: I001

from api import extraer_json
from nucleo.texto import clave

from app.facturas.enriquecer import MODELO_ENRIQUECER, nulo, partir
from app.base.llm import pedir_json
from app.catalogo.normalizar import normalizar
from scripts.catalogo import DIR_IMAGENES

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MODELO_ALIAS = os.environ.get("MODELO_ALIAS", MODELO_ENRIQUECER)
RUTA_ENTRADA = DIR_IMAGENES / "atributos_catalogo.json"
RUTA_SALIDA = DIR_IMAGENES / "alias_catalogo.json"
DIR_CRUDO = DIR_DATOS / "alias" / "crudo"
LOTE = 10
MAX_ALIAS = 3


# --------------------------------------------------------------------------
# El prompt
# --------------------------------------------------------------------------

SISTEMA = """Sos vendedor en un local multirubro de Argentina: librería, \
algo de electrónica y juguetería. Los clientes piden por WhatsApp, con sus \
palabras. Recibís una lista JSON de productos, cada uno con un "id", el \
"nombre" tal como figura en la factura del proveedor (mayúsculas, abreviado, a \
veces cortado), su "tipo" y su "marca".

Para cada producto devolvés los alias: los nombres con los que un cliente \
argentino lo pediría y que el nombre y el tipo NO dicen. Por ejemplo, el nombre \
genérico de uso cotidiano, una marca que la gente usa como nombre común, o un \
sinónimo regional.

Reglas:
- Entre 0 y 3 alias por producto, en minúsculas.
- Un alias tiene que agregar algo: si sólo repite palabras del nombre o del \
tipo, no va.
- Sin atributos: nada de colores, medidas, cantidades ni modelos.
- No inventes: si no hay un nombre coloquial que la gente use de verdad, la \
lista va vacía. Una lista vacía es una respuesta normal.
- Cada producto se resuelve mirando SOLO su propio nombre.

Devolvés SOLO un objeto JSON con esta forma, un elemento por producto \
recibido, con el MISMO id, sin omitir ni agregar ninguno:

{"productos": [{"id": int, "alias": [str]}]}"""

# Productos que NO están en el catálogo, con palabras que no aparecen en las
# consultas de prueba. Uno con lista vacía, a propósito: el caso normal.
EJEMPLOS = [
    ({"nombre": "CORRECTOR LIQUIDO PELIKAN X 7 ML", "tipo": "corrector líquido",
      "marca": "PELIKAN"}, ["liquid paper"]),
    ({"nombre": "REGLA PLASTICA 30 CM. TRANSPARENTE", "tipo": "regla",
      "marca": None}, []),
    ({"nombre": "CINTA ADHESIVA TRANSP. 12 MM X 30 MTS", "tipo": "cinta adhesiva",
      "marca": None}, ["cinta scotch"]),
]

ESQUEMA = {
    "type": "object", "required": ["productos"],
    "properties": {"productos": {"type": "array", "items": {
        "type": "object", "required": ["id", "alias"],
        "properties": {
            "id": {"type": "integer"},
            "alias": {"type": "array", "items": {"type": "string"},
                      "maxItems": MAX_ALIAS},
        },
    }}},
}


def _entrada(productos: list[dict]) -> str:
    return json.dumps([{"id": p["id"], "nombre": p["nombre"], "tipo": p["tipo"],
                        "marca": p["marca"]} for p in productos], ensure_ascii=False)


def mensajes(productos: list[dict]) -> list[dict]:
    """El sistema, los ejemplos como un turno resuelto, y después el lote."""
    ej_in = [{"id": i, **p} for i, (p, _) in enumerate(EJEMPLOS)]
    ej_out = {"productos": [{"id": i, "alias": a} for i, (_, a) in enumerate(EJEMPLOS)]}
    return [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": json.dumps(ej_in, ensure_ascii=False)},
        {"role": "assistant", "content": json.dumps(ej_out, ensure_ascii=False)},
        {"role": "user", "content": _entrada(productos)},
    ]


# --------------------------------------------------------------------------
# Validación (pura: sin red)
# --------------------------------------------------------------------------

def limpiar(alias, nombre: str, tipo: str | None) -> list[str]:
    """Los alias crudos de un producto → los que valen, en orden.

    Minúsculas y espacios colapsados; fuera los nulos, los repetidos (por
    `clave`) y los que no agregan nada: todas sus palabras ya están en el nombre
    o el tipo. Esa última es la regla del prompt, controlada acá porque el
    modelo no siempre la cumple. Como mucho `MAX_ALIAS`.
    """
    if not isinstance(alias, list):
        return []
    ya = set(normalizar(f"{nombre} {tipo or ''}").split())
    salida, vistos = [], set()
    for a in alias:
        if not isinstance(a, str) or nulo(a):
            continue
        a = " ".join(a.lower().split())
        palabras = set(normalizar(a).split())
        if not palabras or palabras <= ya or clave(a) in vistos:
            continue
        vistos.add(clave(a))
        salida.append(a)
    return salida[:MAX_ALIAS]


def validar(productos: list[dict], crudo: str | None) -> tuple[dict[int, list[str]], list[int], list[str]]:
    """Respuesta cruda de un lote → (alias por id, ids que faltan, avisos).

    Mismo criterio que `enriquecer.validar_lote`: un id vale si vuelve
    exactamente una vez; uno que no se pidió se descarta con aviso.
    """
    por_id = {p["id"]: p for p in productos}
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("productos") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return {}, list(por_id), ["respuesta sin JSON válido"]

    vistos, avisos = {}, []
    for r in lista:
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        if isinstance(rid, str) and rid.strip().isdigit():
            rid = int(rid)
        if rid not in por_id:
            avisos.append(f"id {rid!r} no pedido: descartado")
            continue
        vistos.setdefault(rid, []).append(r)

    ok, faltan = {}, []
    for i, p in por_id.items():
        rs = vistos.get(i, [])
        if len(rs) == 1:
            ok[i] = limpiar(rs[0].get("alias"), p["nombre"], p["tipo"])
        else:
            faltan.append(i)
            if rs:
                avisos.append(f"id {i} devuelto {len(rs)} veces")
    return ok, faltan, avisos


# --------------------------------------------------------------------------
# La llamada
# --------------------------------------------------------------------------

def pedir(productos: list[dict], modelo: str) -> dict:
    """Una llamada para el lote → el sobre crudo, del caché si ya se pidió."""
    return pedir_json(mensajes(productos), ESQUEMA, "alias", modelo, DIR_CRUDO,
                      firma=[SISTEMA, EJEMPLOS, _entrada(productos)],
                      max_tokens=150 + 60 * len(productos))


def proponer(productos: list[dict], modelo: str = MODELO_ALIAS,
             lote: int = LOTE) -> tuple[dict[int, list[str]], list[str]]:
    """Todos los productos → (alias por id, avisos). Un id ausente del dict es
    un producto que ni el reintento individual resolvió."""
    resueltos, avisos = {}, []
    por_id = {p["id"]: p for p in productos}

    def correr(ids: list[int]) -> list[int]:
        sobre = pedir([por_id[i] for i in ids], modelo)
        estado = "caché" if sobre.get("cache") else f"{sobre.get('latencia_s', '?')} s"
        print(f"  lote {ids[0]}–{ids[-1]}: {estado}")
        if sobre.get("error"):
            avisos.append(f"lote {ids}: {sobre['error']}")
        ok, faltan, av = validar([por_id[i] for i in ids], sobre.get("crudo"))
        resueltos.update(ok)
        avisos.extend(f"lote {ids}: {a}" for a in av)
        return faltan

    pendientes = []
    for ids in partir(list(por_id), lote):
        pendientes += correr(ids)
    for i in pendientes:
        if lote == 1 or correr([i]):
            avisos.append(f"sin resolver: {por_id[i]['nombre']!r}")
    return resueltos, avisos


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.alias")
    ap.add_argument("--forzar", action="store_true",
                    help="reescribe alias_catalogo.json aunque exista")
    a = ap.parse_args(argv)

    if RUTA_SALIDA.exists() and not a.forzar:
        print(f"{RUTA_SALIDA.name} ya existe y puede tener tu revisión adentro. "
              f"`--forzar` para reescribirlo.")
        return 1

    entrada = json.loads(RUTA_ENTRADA.read_text(encoding="utf-8"))
    productos = [{"id": i, "nombre": e["descripcion"], "tipo": e.get("tipo"),
                  "marca": e.get("marca")} for i, e in enumerate(entrada)]
    print(f"{len(productos)} productos, lotes de {LOTE}, modelo {MODELO_ALIAS}")
    resueltos, avisos = proponer(productos)

    salida = [{"nombre": p["nombre"], "alias": resueltos.get(p["id"], []),
               "nota": "" if p["id"] in resueltos else "sin resolver: el modelo no respondió"}
              for p in productos]
    RUTA_SALIDA.write_text(
        "[\n" + ",\n".join("  " + json.dumps(s, ensure_ascii=False) for s in salida) + "\n]\n",
        encoding="utf-8")

    con = sum(bool(s["alias"]) for s in salida)
    print(f"\n{con} de {len(salida)} productos con algún alias → {RUTA_SALIDA}")
    for av in avisos:
        print(f"aviso: {av}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
