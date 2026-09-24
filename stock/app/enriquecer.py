"""enriquecer.py — tipo, marca, color y unidad de cada renglón de una factura.

    from app.enriquecer import enriquecer, enriquecer_factura
    enriquecer(["ADHESIVO EN BARRA VOLIBARRA X 40 GRS."], lote=10)
    enriquecer_factura("20260923-161623-3f0fd3")   # → data/enriquecido/<id>.json

Es la información que después va a llenar `producto.marca` y `categoria`, y
sale de la `descripcion` tal cual la leyó el pipeline B, con sus truncamientos.
El modelo es Gemma 4 31B por la Gemini API (`GEMINI_API_KEY` en el `.env`),
que en la prueba de `scripts/atributos.py` fue el que acertó 13/15 productos.

**Nada del flujo actual importa este módulo**, y eso es a propósito mientras
se decide cómo integrarlo: `main.py`, `confirmar.py` y la base no se enteran de
que existe. Por lo mismo `google-genai` se importa adentro de `_cliente()` y no
arriba, igual que `openai` en `api.get_client`: importar esto no exige el SDK
ni la key, y los tests de las funciones puras corren sin red. Se instala
aparte, con `requirements-enriquecer.txt`.

Lotes
-----
Se piden varios renglones por llamada, cada uno con un `id`. El prompt fijo
(instrucciones + ejemplos) se paga una vez por lote, y una factura de 50
renglones son 5 llamadas y no 50, que importa con el límite de requests del
plan gratis. El costo es que el modelo puede desalinear: en la prueba de humo
devolvió `id: 2` en un lote de ids 0 y 1. Por eso `validar_lote` exige que
cada id vuelva exactamente una vez, y los que no vuelven bien se piden de a
uno. Un lote de 1 es el caso individual: no hay dos prompts.

Lo que la Gemini API acepta para Gemma (probado el 2026-09-23)
---------------------------------------------------------------
- `response_schema` con `types.Schema` sí. `response_json_schema` (JSON
  Schema estándar) da 500 siempre, en menos de un segundo.
- El esquema no se respeta del todo: una vez apareció un ```` ``` ```` suelto
  después del JSON. Por eso se parsea con `api.extraer_json` y no con
  `json.loads`.
- El razonamiento no se puede apagar: `thinking_budget` y `thinking_level`
  dan 400/500. Con el esquema puesto no reporta tokens de razonamiento, pero
  una llamada igual tarda 20-40 s.

Como `llm/extraccion.py`, se guarda la respuesta CRUDA de cada llamada en
`data/enriquecido/crudo/` y el parseo corre sobre ese caché. La clave del
caché incluye el prompt: cambiar las reglas no reusa respuestas viejas, y
tampoco las borra.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

from api import extraer_json
from nucleo.texto import clave

from .entorno import DIR_DATOS
from .subidas import leer_extraccion

__all__ = ["MODELO_ENRIQUECER", "DIR_ENRIQUECIDO", "REGLAS", "EJEMPLOS",
           "UNIDADES", "NULOS", "partir", "validar_lote", "pedir_lote",
           "enriquecer", "enriquecer_factura"]

MODELO_ENRIQUECER = os.environ.get("MODELO_ENRIQUECER", "gemma-4-31b-it")
DIR_ENRIQUECIDO = DIR_DATOS / "enriquecido"
DIR_CRUDO = DIR_ENRIQUECIDO / "crudo"
LOTE = 10
CAMPOS = ("tipo", "marca", "color", "unidad")


# --------------------------------------------------------------------------
# El prompt
# --------------------------------------------------------------------------

# Las reglas por campo. `scripts/atributos.py` las reusa tal cual para el
# prompt de un renglón que se midió contra NVIDIA.
REGLAS = """Reglas:
- tipo: qué es el producto, sustantivo genérico en minúsculas y singular \
("cuaderno", "marcador para pizarra"). Sin marca, color ni medidas.
- marca: el fabricante o marca comercial, como aparece. null si no hay.
- color: el color del producto en minúsculas, completo si viene cortado \
("VERD" → "verde"). null si la descripción no dice un color. Acabados como \
mate o satinado NO son color.
- unidad: el contenido o la cantidad por envase: volumen, peso, largo de un \
rollo, cantidad de hojas o de unidades. "unidad" es una de: ml, cc, g, kg, l, \
m, hojas, u. Las medidas de TAMAÑO (ancho x alto, largo de una tijera) NO son \
unidad. null si no hay.
- No inventes: si un dato no está en el texto, va null."""

SISTEMA = """Sos un catalogador de una librería argentina. Recibís una lista \
JSON de renglones de una factura de proveedor, cada uno con un "id" y la \
"descripcion" del producto tal como aparece (mayúsculas, abreviada, a veces \
cortada al final). Devolvés SOLO un objeto JSON con esta forma, un elemento \
por renglón recibido, con el MISMO id, sin omitir ni agregar ninguno:

{"renglones": [{"id": int, "tipo": str, "marca": str|null, "color": str|null, \
"unidad": {"valor": número, "unidad": str}|null}]}

Cada renglón se resuelve mirando SOLO su propia descripción.

""" + REGLAS

EJEMPLOS = [
    ("BASE EQ ACRILICA X 200 ML. 210 BLANCO",
     {"tipo": "base acrílica", "marca": "EQ", "color": "blanco",
      "unidad": {"valor": 200, "unidad": "ml"}}),
    ("CLIP EZCO FORRADO Nº 4 X 100 U (33 MM)",
     {"tipo": "clip", "marca": "EZCO", "color": None,
      "unidad": {"valor": 100, "unidad": "u"}}),
    ("BASTIDOR ENTELADO BASIC FIME DE 18 X 24 CM.",
     {"tipo": "bastidor entelado", "marca": "FIME", "color": None, "unidad": None}),
]

UNIDADES_VALIDAS = ["ml", "cc", "g", "kg", "l", "m", "hojas", "u"]


def _esquema():
    """El esquema en `types.Schema`, el único formato que Gemma acepta acá."""
    from google.genai import types

    S, T = types.Schema, types.Type
    renglon = S(type=T.OBJECT, required=["id", *CAMPOS], properties={
        "id": S(type=T.INTEGER),
        "tipo": S(type=T.STRING),
        "marca": S(type=T.STRING, nullable=True),
        "color": S(type=T.STRING, nullable=True),
        "unidad": S(type=T.OBJECT, nullable=True, required=["valor", "unidad"],
                    properties={"valor": S(type=T.NUMBER),
                                "unidad": S(type=T.STRING, enum=UNIDADES_VALIDAS)}),
    })
    return S(type=T.OBJECT, required=["renglones"],
             properties={"renglones": S(type=T.ARRAY, items=renglon)})


def _entrada(renglones: list[dict]) -> str:
    return json.dumps([{"id": r["id"], "descripcion": r["descripcion"]} for r in renglones],
                      ensure_ascii=False)


def _contenidos(renglones: list[dict]) -> list[dict]:
    """Los tres ejemplos como un turno resuelto, y después el lote."""
    ejemplo_in = [{"id": i, "descripcion": d} for i, (d, _) in enumerate(EJEMPLOS)]
    ejemplo_out = {"renglones": [{"id": i, **s} for i, (_, s) in enumerate(EJEMPLOS)]}
    return [
        {"role": "user", "parts": [{"text": json.dumps(ejemplo_in, ensure_ascii=False)}]},
        {"role": "model", "parts": [{"text": json.dumps(ejemplo_out, ensure_ascii=False)}]},
        {"role": "user", "parts": [{"text": _entrada(renglones)}]},
    ]


# --------------------------------------------------------------------------
# Normalización y validación (puras: sin red, sin SDK)
# --------------------------------------------------------------------------

NULOS = {"", "null", "none", "n/a", "na", "ninguno", "ninguna", "sin marca", "-"}

UNIDADES = {
    "ml": "ml", "mililitros": "ml", "cc": "cc", "cm3": "cc",
    "g": "g", "gr": "g", "grs": "g", "gramos": "g", "kg": "kg", "l": "l", "lt": "l",
    "m": "m", "mt": "m", "mts": "m", "metros": "m",
    "hojas": "hojas", "hoja": "hojas", "hjs": "hojas", "hj": "hojas",
    "u": "u", "un": "u", "uni": "u", "unid": "u", "unidad": "u", "unidades": "u",
}


def nulo(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NULOS)


def _texto(v, minusculas: bool) -> str | None:
    if nulo(v) or not isinstance(v, str):
        return None
    v = " ".join(v.split())
    return v.lower() if minusculas else v


def _unidad(v) -> dict | None:
    """`{"valor": "250", "unidad": "ML"}` → `{"valor": 250.0, "unidad": "ml"}`.
    Una unidad fuera de la tabla cuenta como ausente: es lo que el esquema
    tampoco permitiría."""
    if not isinstance(v, dict) or nulo(v.get("valor")) or nulo(v.get("unidad")):
        return None
    try:
        valor = float(str(v["valor"]).replace(",", "."))
    except ValueError:
        return None
    unidad = UNIDADES.get(str(v["unidad"]).strip().lower().rstrip("."))
    return {"valor": valor, "unidad": unidad} if unidad else None


def normalizar(pred: dict) -> dict:
    return {"tipo": _texto(pred.get("tipo"), True),
            "marca": _texto(pred.get("marca"), False),
            "color": _texto(pred.get("color"), True),
            "unidad": _unidad(pred.get("unidad"))}


def partir(items: list, tamano: int) -> list[list]:
    if tamano < 1:
        raise ValueError(f"lote tiene que ser >= 1, no {tamano}")
    return [items[i:i + tamano] for i in range(0, len(items), tamano)]


def validar_lote(ids: list[int], crudo: str | None) -> tuple[dict[int, dict], list[int], list[str]]:
    """Respuesta cruda de un lote → (atributos por id, ids que faltan, avisos).

    Un id vale sólo si vuelve exactamente una vez: un id duplicado no dice
    cuál de las dos respuestas es la suya, así que va a `faltan` igual que uno
    ausente. Un id que no se pidió se descarta con aviso — es la señal de que
    el modelo desalineó el lote.
    """
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("renglones") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return {}, list(ids), ["respuesta sin JSON válido"]

    pedidos, vistos, avisos = set(ids), {}, []
    for r in lista:
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        if isinstance(rid, str) and rid.strip().isdigit():
            rid = int(rid)
        if rid not in pedidos:
            avisos.append(f"id {rid!r} no pedido: descartado")
            continue
        vistos.setdefault(rid, []).append(r)

    ok, faltan = {}, []
    for i in ids:
        respuestas = vistos.get(i, [])
        if len(respuestas) == 1:
            ok[i] = normalizar(respuestas[0])
        else:
            faltan.append(i)
            if respuestas:
                avisos.append(f"id {i} devuelto {len(respuestas)} veces")
    return ok, faltan, avisos


# --------------------------------------------------------------------------
# La llamada
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _cliente():
    from google import genai
    from google.genai import types

    # El SDK lee GEMINI_API_KEY del entorno, que `entorno` ya volcó del `.env`.
    return genai.Client(http_options=types.HttpOptions(timeout=180_000))


def _ruta_crudo(renglones: list[dict], modelo: str) -> Path:
    firma = json.dumps([modelo, SISTEMA, EJEMPLOS, _entrada(renglones)], ensure_ascii=False)
    h = hashlib.sha1(firma.encode("utf-8")).hexdigest()[:16]
    return DIR_CRUDO / f"{h}_{modelo.replace('/', '_')}.json"


def pedir_lote(renglones: list[dict], modelo: str = MODELO_ENRIQUECER,
               refrescar: bool = False, reintentos: int = 3) -> dict:
    """Una llamada para `renglones` (`[{"id", "descripcion"}]`) → el sobre crudo.

    Del caché si ya se pidió exactamente este lote con este prompt. Reintenta
    429 y 5xx con espera creciente —en la prueba de humo hubo un 503 "high
    demand"—; un 4xx es un pedido mal armado y no se reintenta.
    """
    ruta = _ruta_crudo(renglones, modelo)
    if ruta.exists() and not refrescar:
        return {**json.loads(ruta.read_text(encoding="utf-8")), "cache": True}

    from google.genai import errors, types

    config = types.GenerateContentConfig(
        system_instruction=SISTEMA, temperature=0,
        response_mime_type="application/json", response_schema=_esquema())
    error = None
    for intento in range(1, reintentos + 2):
        t0 = time.time()
        try:
            r = _cliente().models.generate_content(
                model=modelo, contents=_contenidos(renglones), config=config)
        except errors.APIError as e:
            error = f"{e.code} {str(e)[:200]}"
            if e.code == 429 or e.code >= 500:
                time.sleep(5 * intento ** 2)
                continue
            break
        uso = r.usage_metadata
        sobre = {
            "modelo": modelo, "entrada": renglones, "intentos": intento,
            "latencia_s": round(time.time() - t0, 2), "crudo": r.text,
            "tokens": {"entrada": uso.prompt_token_count, "salida": uso.candidates_token_count,
                       "razonamiento": uso.thoughts_token_count} if uso else None,
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(sobre, ensure_ascii=False, indent=1), encoding="utf-8")
        return {**sobre, "cache": False}
    return {"modelo": modelo, "entrada": renglones, "crudo": None,
            "error": error, "intentos": intento, "cache": False}


# --------------------------------------------------------------------------
# Lo que se usa desde afuera
# --------------------------------------------------------------------------

def enriquecer(descripciones: list[str | None], lote: int = LOTE,
               modelo: str = MODELO_ENRIQUECER, refrescar: bool = False) -> dict:
    """Una lista de descripciones → sus atributos, en el mismo orden.

    Devuelve `{"renglones": [dict | None, ...], "avisos": [...], "stats": {...}}`.
    `None` es un renglón que ni el reintento individual resolvió (o una
    descripción vacía). `stats` es lo que mide `scripts/atributos.py`:
    llamadas, reintentos individuales, latencia y tokens.

    Las descripciones repetidas se piden una sola vez: la clave es
    `nucleo.texto.clave`, la misma que usa el resto de stock para decir "el
    mismo texto".
    """
    unicas: dict[str, int] = {}
    for d in descripciones:
        if d and not nulo(d):
            unicas.setdefault(clave(d), len(unicas))
    textos = {i: next(d for d in descripciones if d and clave(d) == k)
              for k, i in unicas.items()}

    resueltos: dict[int, dict] = {}
    avisos: list[str] = []
    stats = {"llamadas": 0, "llamadas_cache": 0, "reintentos_individuales": 0,
             "latencia_s": 0.0, "tokens_salida": 0, "tokens_entrada": 0}

    def correr(ids: list[int]) -> list[int]:
        sobre = pedir_lote([{"id": i, "descripcion": textos[i]} for i in ids],
                           modelo, refrescar)
        stats["llamadas"] += 1
        stats["llamadas_cache"] += sobre.get("cache", False)
        stats["latencia_s"] += sobre.get("latencia_s", 0.0)
        if sobre.get("tokens"):
            stats["tokens_salida"] += sobre["tokens"]["salida"] or 0
            stats["tokens_entrada"] += sobre["tokens"]["entrada"] or 0
        if sobre.get("error"):
            avisos.append(f"lote {ids}: {sobre['error']}")
        ok, faltan, av = validar_lote(ids, sobre.get("crudo"))
        resueltos.update(ok)
        avisos.extend(f"lote {ids}: {a}" for a in av)
        return faltan

    pendientes = []
    for ids in partir(list(textos), lote):
        pendientes += correr(ids)
    if lote > 1:
        for i in pendientes:
            stats["reintentos_individuales"] += 1
            if correr([i]):
                avisos.append(f"sin resolver: {textos[i]!r}")
    else:
        avisos += [f"sin resolver: {textos[i]!r}" for i in pendientes]

    stats["latencia_s"] = round(stats["latencia_s"], 2)
    renglones = [resueltos.get(unicas[clave(d)]) if d and not nulo(d) else None
                 for d in descripciones]
    return {"renglones": renglones, "avisos": avisos, "stats": stats}


def enriquecer_factura(id_subida: str, lote: int = LOTE, modelo: str = MODELO_ENRIQUECER,
                       refrescar: bool = False) -> Path:
    """Una factura ya procesada → `data/enriquecido/<id>.json`.

    Lee el `doc` con `subidas.leer_extraccion`, que no importa `llm`. No toca
    `data/facturas/`, ni la base, ni `producto`: escribir ahí es el paso de
    integración, que todavía no se decidió.
    """
    factura = leer_extraccion(id_subida)
    if factura is None:
        raise LookupError(f"no hay una factura procesada con id {id_subida!r}")
    items = factura["doc"]["items"]
    res = enriquecer([it.get("descripcion") for it in items], lote, modelo, refrescar)

    DIR_ENRIQUECIDO.mkdir(parents=True, exist_ok=True)
    destino = DIR_ENRIQUECIDO / f"{id_subida}.json"
    destino.write_text(json.dumps({
        "id": id_subida, "modelo": modelo, "lote": lote,
        "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
        "renglones": [{"fila": i, "descripcion": it.get("descripcion"),
                       **(attrs or dict.fromkeys(CAMPOS))}
                      for i, (it, attrs) in enumerate(zip(items, res["renglones"]))],
        "avisos": res["avisos"], "stats": res["stats"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino
