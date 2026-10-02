"""interpretar.py — un mensaje de cliente → la lista de productos que pide.

    from app.conversacion.interpretar import interpretar
    interpretar("hola necesito una birome negra y un cuaderno")
    # → {"pedidos": [{"texto": "birome negra", "tipo": "bolígrafo", ...},
    #                {"texto": "cuaderno", ...}], "latencia_s": ..., ...}

Etapa 1.3 del plan de búsqueda conversacional. La etapa 0 mostró que el relleno
("hola, necesito…") y los pedidos múltiples dejan a `buscar()` sin candidatos
aunque el producto esté: "cartulina verde" se encuentra sola, pero no dentro de
"hola, necesito cartulina verde". Esto separa los pedidos y les saca el relleno
antes de buscar.

Cada pedido trae:
    texto   lo que pide, en SUS palabras y sin relleno. Es lo que se busca. No
            se traduce a nombre de catálogo: "birome" queda "birome", y
            resolver eso es trabajo de los alias y los embeddings, que es lo
            que se mide.
    tipo    qué es, genérico, si se deduce sin adivinar; si no, null.
    marca   sólo si el cliente la nombra.
    color   sólo si el cliente lo dice.
`tipo`, `marca` y `color` son los slots que va a usar β (etapa 5); en la
etapa 1 la búsqueda usa sólo `texto`.

El modelo es `MODELO_INTERPRETAR` (por defecto el mismo de `enriquecer`). La
latencia de cada llamada se devuelve porque en un chat importa: Gemma tardó
~30 s por lote de 10 productos en `scripts/alias.py`.
"""

from __future__ import annotations

import json
import os

from ..base.entorno import DIR_DATOS  # noqa: I001

from api import extraer_json

from ..base.llm import MODELO_ENRIQUECER, nulo, pedir_json

__all__ = ["MODELO_INTERPRETAR", "interpretar", "validar", "SISTEMA", "EJEMPLOS"]

MODELO_INTERPRETAR = os.environ.get("MODELO_INTERPRETAR", MODELO_ENRIQUECER)
DIR_CRUDO = DIR_DATOS / "interpretar" / "crudo"
MAX_PEDIDOS = 10

SISTEMA = """Atendés el WhatsApp de un local multirubro de Argentina: \
librería, algo de electrónica y juguetería. Recibís el mensaje de un cliente y \
separás los productos que pide. Por cada producto devolvés:

- texto: lo que pide, con SUS palabras. Sacás saludos, cortesía y verbos de \
pedido ("hola", "tenés", "necesito", "busco"). Dejás todo lo que describe al \
producto: qué es, para qué lo quiere, para quién, color, tamaño, marca. No lo \
traduzcas ni lo corrijas.
- tipo: qué producto es, sustantivo genérico en minúsculas y singular, sólo si \
se deduce sin adivinar. Si no, null.
- marca: sólo si el cliente la nombra. Si no, null.
- color: sólo si el cliente lo dice, en minúsculas. Si no, null.

Si el mensaje no pide ningún producto, la lista va vacía.

Devolvés SOLO un objeto JSON con esta forma:
{"pedidos": [{"texto": str, "tipo": str|null, "marca": str|null, "color": str|null}]}"""

# Mensajes que no son de las consultas de prueba, con productos que no están
# en el catálogo: enseñan la forma, no las respuestas.
EJEMPLOS = [
    ("buenas! tenés resaltadores amarillos y una regla de 30?",
     [{"texto": "resaltadores amarillos", "tipo": "resaltador", "marca": None,
       "color": "amarillo"},
      {"texto": "regla de 30", "tipo": "regla", "marca": None, "color": None}]),
    ("hola, busco algo para envolver un regalo de cumple",
     [{"texto": "algo para envolver un regalo de cumple", "tipo": None,
       "marca": None, "color": None}]),
    ("gracias!!", []),
]

ESQUEMA = {
    "type": "object", "required": ["pedidos"],
    "properties": {"pedidos": {"type": "array", "maxItems": MAX_PEDIDOS, "items": {
        "type": "object", "required": ["texto", "tipo", "marca", "color"],
        "properties": {
            "texto": {"type": "string"},
            "tipo": {"type": ["string", "null"]},
            "marca": {"type": ["string", "null"]},
            "color": {"type": ["string", "null"]},
        },
    }}},
}


def mensajes(mensaje: str) -> list[dict]:
    """El sistema, cada ejemplo como un turno resuelto, y el mensaje."""
    salida = [{"role": "system", "content": SISTEMA}]
    for m, pedidos in EJEMPLOS:
        salida += [{"role": "user", "content": m},
                   {"role": "assistant",
                    "content": json.dumps({"pedidos": pedidos}, ensure_ascii=False)}]
    return salida + [{"role": "user", "content": mensaje}]


def _campo(v, minusculas: bool) -> str | None:
    if not isinstance(v, str) or nulo(v):
        return None
    v = " ".join(v.split())
    return v.lower() if minusculas else v


def validar(crudo: str | None) -> tuple[list[dict] | None, list[str]]:
    """Respuesta cruda → (pedidos, avisos). `None` si no hubo JSON usable.

    Un pedido sin `texto` se descarta con aviso: sin eso no hay qué buscar.
    """
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("pedidos") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return None, ["respuesta sin JSON válido"]
    pedidos, avisos = [], []
    for p in lista[:MAX_PEDIDOS]:
        if not isinstance(p, dict):
            continue
        texto = _campo(p.get("texto"), minusculas=False)
        if not texto:
            avisos.append(f"pedido sin texto descartado: {p!r}")
            continue
        pedidos.append({"texto": texto, "tipo": _campo(p.get("tipo"), True),
                        "marca": _campo(p.get("marca"), False),
                        "color": _campo(p.get("color"), True)})
    return pedidos, avisos


def interpretar(mensaje: str, modelo: str = MODELO_INTERPRETAR) -> dict:
    """El mensaje → `{"pedidos": [...] | None, "avisos", "latencia_s", "cache", "modelo"}`.

    `pedidos` es None cuando el modelo no respondió o no devolvió JSON: quien
    llama decide si reintentar o buscar el mensaje entero.
    """
    sobre = pedir_json(mensajes(mensaje), ESQUEMA, "pedidos", modelo, DIR_CRUDO,
                       firma=[SISTEMA, EJEMPLOS, mensaje], max_tokens=600, timeout=120)
    pedidos, avisos = validar(sobre.get("crudo"))
    if sobre.get("error"):
        avisos.insert(0, sobre["error"])
    return {"pedidos": pedidos, "avisos": avisos, "modelo": modelo,
            "latencia_s": sobre.get("latencia_s"), "cache": sobre.get("cache", False)}
