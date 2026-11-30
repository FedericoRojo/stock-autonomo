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

Con pedidos abiertos (etapa 5.3)
--------------------------------
    interpretar("la birome de aluminio. y el cuaderno epica azul",
                abiertos=[{"texto": "birome negra", "le_dijiste": "Tengo estas…"},
                          {"texto": "cuaderno", "le_dijiste": None}])
    # → {"partes": [{"pedido": 0, "texto": "la birome de aluminio", ...},
    #               {"pedido": 1, "texto": "el cuaderno epica azul", ...}], ...}

En medio de una conversación, cada parte del mensaje va al pedido abierto al
que responde (`pedido`, el índice en `abiertos`) o es un pedido nuevo
(`pedido: None`). `le_dijiste` es lo último que el cliente leyó sobre ese
pedido —la pregunta o la lista, tal como salió— o None si espera sin acción.
Es la asignación de respuestas a pedidos del doc. Sin abiertos es la llamada
de siempre, con el mismo prompt y la misma clave de caché: el piso no cambia.

Una sola excepción a "con sus palabras": si el cliente elige de una lista por
posición ("la segunda", "el último"), `texto` lleva el nombre del producto
como figuraba en la lista. El filtro no ve la numeración que vio el cliente,
y resolver "la segunda" en código no escala.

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
from .filtrar import unir

__all__ = ["MODELO_INTERPRETAR", "interpretar", "validar", "SISTEMA", "EJEMPLOS",
           "SISTEMA_ABIERTOS", "EJEMPLOS_ABIERTOS", "mensajes_abiertos", "validar_abiertos"]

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


# --------------------------------------------------------------------------
# Con pedidos abiertos
# --------------------------------------------------------------------------

SISTEMA_ABIERTOS = """Atendés el WhatsApp de un local multirubro de Argentina: \
librería, algo de electrónica y juguetería. Estás en medio de una \
conversación: el cliente ya pidió productos y algunos siguen abiertos, porque \
le hiciste una pregunta, le mostraste una lista o todavía no llegaste a \
atenderlos.

Recibís un objeto JSON con:
- "abiertos": los pedidos abiertos. Cada uno tiene un "pedido" (número), el \
"texto" de lo que pidió hasta ahora (si aclaró en varios mensajes, separados \
por " / ") y "le_dijiste": lo último que le escribiste sobre ese pedido, o \
null si todavía no le dijiste nada.
- "mensaje": el mensaje nuevo del cliente.

Separás el mensaje en partes, una por producto. Por cada parte devolvés:
- pedido: el número del pedido abierto al que se refiere (contesta lo que le \
preguntaste, elige de la lista o aclara lo que pidió). null si es un producto \
que no está entre los abiertos.
- texto: lo que dice de ese producto, con SUS palabras. Sacás saludos, \
cortesía y verbos de pedido. No lo traduzcas ni lo corrijas. Única excepción: \
si elige de una lista por posición o señalando ("la segunda", "el 2", "el \
último"), en texto va el nombre de ese producto tal como figura en la lista.
- tipo: qué producto es, sustantivo genérico en minúsculas y singular, sólo si \
se deduce sin adivinar (puede salir del pedido). Si no, null.
- marca: sólo si el cliente la nombra. Si no, null.
- color: sólo si el cliente lo dice, en minúsculas. Si no, null.

Si el mensaje no dice nada de ningún producto ("gracias", "ok"), la lista va \
vacía.

Devolvés SOLO un objeto JSON con esta forma:
{"partes": [{"pedido": int|null, "texto": str, "tipo": str|null, "marca": str|null, "color": str|null}]}"""

# Productos que no están en el catálogo: enseñan la forma, no las respuestas.
EJEMPLOS_ABIERTOS = [
    ([{"texto": "globos",
       "le_dijiste": "¿Qué tipo de globo buscás? Tengo perlado, metalizado, látex."},
      {"texto": "serpentina", "le_dijiste": None}],
     "los metalizados. y la serpentina que sea dorada",
     [{"pedido": 1, "texto": "los metalizados", "tipo": "globo", "marca": None,
       "color": None},
      {"pedido": 2, "texto": "la serpentina que sea dorada", "tipo": "serpentina",
       "marca": None, "color": "dorado"}]),
    ([{"texto": "globos rojos",
       "le_dijiste": "Tengo estas opciones:\n1. GLOBO PERLADO N° 12 X 50 U ROJO\n"
                     "2. GLOBO PERLADO N° 9 X 50 U ROJO\n¿Cuál querés?"}],
     "el segundo! ah y tenés velitas de cumple?",
     [{"pedido": 1, "texto": "GLOBO PERLADO N° 9 X 50 U ROJO", "tipo": "globo",
       "marca": None, "color": "rojo"},
      {"pedido": None, "texto": "velitas de cumple", "tipo": "vela", "marca": None,
       "color": None}]),
    ([{"texto": "piñata", "le_dijiste": "¿Qué personaje buscás? Tengo unicornio, dinosaurio."}],
     "dale gracias, lo pienso",
     []),
]

ESQUEMA_ABIERTOS = {
    "type": "object", "required": ["partes"],
    "properties": {"partes": {"type": "array", "maxItems": MAX_PEDIDOS, "items": {
        "type": "object", "required": ["pedido", "texto", "tipo", "marca", "color"],
        "properties": {
            "pedido": {"type": ["integer", "null"]},
            "texto": {"type": "string"},
            "tipo": {"type": ["string", "null"]},
            "marca": {"type": ["string", "null"]},
            "color": {"type": ["string", "null"]},
        },
    }}},
}


def entrada_abiertos(abiertos: list[dict]) -> list[dict]:
    """Lo que ve el LLM de cada abierto: número 1..n, texto y lo último dicho."""
    return [{"pedido": i, "texto": a["texto"], "le_dijiste": a.get("le_dijiste")}
            for i, a in enumerate(abiertos, 1)]


def _usuario_abiertos(abiertos: list[dict], mensaje: str) -> str:
    return json.dumps({"abiertos": entrada_abiertos(abiertos), "mensaje": mensaje},
                      ensure_ascii=False)


def mensajes_abiertos(mensaje: str, abiertos: list[dict]) -> list[dict]:
    """El sistema, cada ejemplo como un turno resuelto, y el mensaje con los abiertos."""
    salida = [{"role": "system", "content": SISTEMA_ABIERTOS}]
    for abs_, m, partes in EJEMPLOS_ABIERTOS:
        salida += [{"role": "user", "content": _usuario_abiertos(abs_, m)},
                   {"role": "assistant",
                    "content": json.dumps({"partes": partes}, ensure_ascii=False)}]
    return salida + [{"role": "user", "content": _usuario_abiertos(abiertos, mensaje)}]


def validar_abiertos(crudo: str | None, n: int) -> tuple[list[dict] | None, list[str]]:
    """Respuesta cruda → (partes, avisos), con `pedido` como índice 0..n-1 en
    `abiertos` o None. `None` si no hubo JSON usable.

    Un número fuera de 1..n pasa a pedido nuevo, con aviso: no se pierde el
    texto. Dos partes al mismo pedido se juntan con `unir()`, y de los slots
    queda el primero que no sea null.
    """
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("partes") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return None, ["respuesta sin JSON válido"]
    partes, avisos, por_pedido = [], [], {}
    for p in lista[:MAX_PEDIDOS]:
        if not isinstance(p, dict):
            continue
        texto = _campo(p.get("texto"), minusculas=False)
        if not texto:
            avisos.append(f"parte sin texto descartada: {p!r}")
            continue
        i = p.get("pedido")
        if i is not None and (isinstance(i, bool) or not isinstance(i, int)
                              or not 1 <= i <= n):
            avisos.append(f"pedido fuera de los abiertos, va como nuevo: {i!r}")
            i = None
        parte = {"pedido": None if i is None else i - 1, "texto": texto,
                 "tipo": _campo(p.get("tipo"), True),
                 "marca": _campo(p.get("marca"), False),
                 "color": _campo(p.get("color"), True)}
        previa = por_pedido.get(parte["pedido"]) if i is not None else None
        if previa is None:
            partes.append(parte)
            if i is not None:
                por_pedido[parte["pedido"]] = parte
            continue
        avisos.append(f"dos partes al pedido {i}: se juntan")
        previa["texto"] = unir([previa["texto"], texto])
        for k in ("tipo", "marca", "color"):
            previa[k] = previa[k] or parte[k]
    return partes, avisos


def interpretar(mensaje: str, modelo: str = MODELO_INTERPRETAR,
                abiertos: list[dict] | None = None, completar_uso: bool = False) -> dict:
    """El mensaje → `{"pedidos": [...] | None, "avisos", "latencia_s", "cache", "modelo"}`.

    `pedidos` es None cuando el modelo no respondió o no devolvió JSON: quien
    llama decide si reintentar o buscar el mensaje entero.

    Con `abiertos` (`[{"texto", "le_dijiste"}]`, no vacía) devuelve `partes`
    en vez de `pedidos`: cada una con su `pedido` (índice en `abiertos`, o
    None si es nuevo). Ver el docstring del módulo.

    `uso` son los tokens de la llamada; `completar_uso`, ver `pedir_json`.
    """
    if abiertos:
        sobre = pedir_json(mensajes_abiertos(mensaje, abiertos), ESQUEMA_ABIERTOS, "partes",
                           modelo, DIR_CRUDO,
                           firma=[SISTEMA_ABIERTOS, EJEMPLOS_ABIERTOS,
                                  entrada_abiertos(abiertos), mensaje],
                           max_tokens=600, timeout=120, completar_uso=completar_uso)
        partes, avisos = validar_abiertos(sobre.get("crudo"), len(abiertos))
        if sobre.get("error"):
            avisos.insert(0, sobre["error"])
        return {"partes": partes, "avisos": avisos, "modelo": modelo, "uso": sobre.get("uso"),
                "latencia_s": sobre.get("latencia_s"), "cache": sobre.get("cache", False)}
    
    sobre = pedir_json(mensajes(mensaje), ESQUEMA, "pedidos", modelo, DIR_CRUDO,
                       firma=[SISTEMA, EJEMPLOS, mensaje], max_tokens=600, timeout=120,
                       completar_uso=completar_uso)
    pedidos, avisos = validar(sobre.get("crudo"))
    if sobre.get("error"):
        avisos.insert(0, sobre["error"])
    return {"pedidos": pedidos, "avisos": avisos, "modelo": modelo, "uso": sobre.get("uso"),
            "latencia_s": sobre.get("latencia_s"), "cache": sobre.get("cache", False)}
