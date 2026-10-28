"""enriquecer.py — tipo, marca, color y unidad de cada renglón de una factura.

    from app.facturas.enriquecer import enriquecer, enriquecer_factura
    enriquecer(["ADHESIVO EN BARRA VOLIBARRA X 40 GRS."], lote=10)
    enriquecer_factura("20260923-161623-3f0fd3")   # → data/enriquecido/<id>.json

Es la información que después va a llenar `producto.marca` y `categoria`, y
sale de la `descripcion` tal cual la leyó el pipeline B, con sus truncamientos.
El modelo es Gemma 4 31B (`google/gemma-4-31b-it`) por la API de NVIDIA, con
la misma `NVIDIA_API_KEY` y el mismo `api.get_client` que el pipeline; en la
prueba de `scripts/atributos.py` fue el que acertó 13/15 productos.
`MODELO_ENRIQUECER` en el entorno cambia a otro modelo del mismo catálogo.
La constante, `EXTRA` y `nulo` viven en `llm.py`, porque los comparte todo el
que llama a un modelo; acá se importan y se re-exportan.

En el flujo
----------
`POST /facturas` llama a `enriquecer_factura()` después de guardar el `doc`, y
el resultado queda en `data/enriquecido/<id>.json` como un artefacto más, igual
que `data/facturas/<id>.json`: se genera una vez y después sólo se lee
(`leer_enriquecido`). Si falla, la factura se devuelve igual y
`avisos_atributos()` dice qué faltó; ese aviso sale del archivo, así que
sobrevive a un F5.

Lo que sale de acá es una PROPUESTA por renglón. Se vuelve atributo de un
producto sólo cuando el usuario confirma un producto nuevo (`confirmar.py`).

Adentro de este módulo el contenido se llama `unidad`, como en el prompt
medido; hacia afuera se llama `contenido` (`a_atributos`), porque `unidad` ya
es la unidad de venta del renglón. No se renombra en el prompt: cambiaría la
clave del caché y lo que midió `scripts/atributos.py`.

`openai` se importa adentro de `_llamar()` y de `api.get_client`, no arriba:
importar esto no exige el SDK ni la key, y los tests de las funciones puras
corren sin red.

Lotes
-----
Se piden varios renglones por llamada, cada uno con un `id`. El prompt fijo
(instrucciones + ejemplos) se paga una vez por lote, y una factura de 50
renglones son 5 llamadas y no 50, que importa con el límite de requests del
plan gratis. El costo es que el modelo puede desalinear: en la prueba de humo
devolvió `id: 2` en un lote de ids 0 y 1. Por eso `validar_lote` exige que
cada id vuelva exactamente una vez, y los que no vuelven bien se piden de a
uno. Un lote de 1 es el caso individual: no hay dos prompts.

La salida estructurada va por `response_format` con JSON Schema; en NVIDIA
`nvext.guided_json` da 400. Igual se parsea con `api.extraer_json` y no con
`json.loads`, que aguanta ruido alrededor del JSON si el esquema no se respeta
del todo.

Como `llm/extraccion.py`, se guarda la respuesta CRUDA de cada llamada en
`data/enriquecido/crudo/` y el parseo corre sobre ese caché. La clave del
caché incluye el prompt: cambiar las reglas no reusa respuestas viejas, y
tampoco las borra.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

# `.entorno` ANTES que `api`: los dos vuelcan un `.env` sin pisar lo ya
# seteado, y el de stock tiene que ganar. Importa ahora que el server también
# carga este módulo.
from ..base.entorno import DIR_DATOS  # noqa: I001

from api import extraer_json, get_client
from nucleo.texto import clave

from ..base.llm import EXTRA, MODELO_ENRIQUECER, NULOS, nulo
from .subidas import leer_extraccion

__all__ = ["MODELO_ENRIQUECER", "EXTRA", "DIR_ENRIQUECIDO", "REGLAS", "EJEMPLOS",
           "UNIDADES", "UNIDADES_VALIDAS", "NULOS", "partir", "validar_lote",
           "pedir_lote", "enriquecer", "enriquecer_factura", "leer_enriquecido",
           "a_atributos", "UNIDADES_CONTABLES", "sugerir_factor",
           "avisos_atributos"]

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


ESQUEMA = {
    "type": "object", "required": ["renglones"],
    "properties": {"renglones": {"type": "array", "items": {
        "type": "object", "required": ["id", *CAMPOS],
        "properties": {
            "id": {"type": "integer"},
            "tipo": {"type": "string"},
            "marca": {"type": ["string", "null"]},
            "color": {"type": ["string", "null"]},
            "unidad": {"type": ["object", "null"], "required": ["valor", "unidad"],
                       "properties": {"valor": {"type": "number"},
                                      "unidad": {"enum": UNIDADES_VALIDAS}}},
        },
    }}},
}


def _entrada(renglones: list[dict]) -> str:
    return json.dumps([{"id": r["id"], "descripcion": r["descripcion"]} for r in renglones],
                      ensure_ascii=False)


def _mensajes(renglones: list[dict]) -> list[dict]:
    """El sistema, los tres ejemplos como un turno resuelto, y después el lote."""
    ejemplo_in = [{"id": i, "descripcion": d} for i, (d, _) in enumerate(EJEMPLOS)]
    ejemplo_out = {"renglones": [{"id": i, **s} for i, (_, s) in enumerate(EJEMPLOS)]}
    return [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": json.dumps(ejemplo_in, ensure_ascii=False)},
        {"role": "assistant", "content": json.dumps(ejemplo_out, ensure_ascii=False)},
        {"role": "user", "content": _entrada(renglones)},
    ]


# --------------------------------------------------------------------------
# Normalización y validación (puras: sin red, sin SDK)
# --------------------------------------------------------------------------

UNIDADES = {
    "ml": "ml", "mililitros": "ml", "cc": "cc", "cm3": "cc",
    "g": "g", "gr": "g", "grs": "g", "gramos": "g", "kg": "kg", "l": "l", "lt": "l",
    "m": "m", "mt": "m", "mts": "m", "metros": "m",
    "hojas": "hojas", "hoja": "hojas", "hjs": "hojas", "hj": "hojas",
    "u": "u", "un": "u", "uni": "u", "unid": "u", "unidad": "u", "unidades": "u",
}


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

class _FalloAPI(Exception):
    """Un error de la API con el código HTTP, o None si fue un timeout o una
    conexión caída."""

    def __init__(self, codigo: int | None, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


def _llamar(renglones: list[dict], modelo: str) -> tuple[str | None, dict | None]:
    import openai

    # Gemma tardó ~66 s por renglón suelto en `scripts/atributos.py`: un lote
    # de 10 necesita más margen que los 150 s de allá.
    cliente = get_client().with_options(timeout=300, max_retries=0)
    try:
        r = cliente.chat.completions.create(
            model=modelo, messages=_mensajes(renglones), temperature=0,
            max_tokens=200 + 100 * len(renglones),
            response_format={"type": "json_schema", "json_schema": {
                "name": "renglones", "schema": ESQUEMA, "strict": True}},
            extra_body=EXTRA.get(modelo))
    except openai.APIStatusError as e:
        raise _FalloAPI(e.status_code, str(e)) from e
    except openai.APIConnectionError as e:          # incluye el timeout
        raise _FalloAPI(None, f"{type(e).__name__}: {e}") from e
    uso = r.usage
    detalle = uso and uso.completion_tokens_details
    return r.choices[0].message.content, ({
        "entrada": uso.prompt_tokens, "salida": uso.completion_tokens,
        "razonamiento": detalle and detalle.reasoning_tokens} if uso else None)


def _ruta_crudo(renglones: list[dict], modelo: str) -> Path:
    firma = json.dumps([modelo, SISTEMA, EJEMPLOS, _entrada(renglones)], ensure_ascii=False)
    h = hashlib.sha1(firma.encode("utf-8")).hexdigest()[:16]
    return DIR_CRUDO / f"{h}_{modelo.replace('/', '_')}.json"


def pedir_lote(renglones: list[dict], modelo: str = MODELO_ENRIQUECER,
               refrescar: bool = False, reintentos: int = 3) -> dict:
    """Una llamada para `renglones` (`[{"id", "descripcion"}]`) → el sobre crudo.

    Del caché si ya se pidió exactamente este lote con este prompt. Reintenta
    429, 5xx y timeouts con espera creciente —en la prueba de humo hubo un 503
    "high demand"—; un 4xx es un pedido mal armado y no se reintenta.
    """
    ruta = _ruta_crudo(renglones, modelo)
    if ruta.exists() and not refrescar:
        return {**json.loads(ruta.read_text(encoding="utf-8")), "cache": True}

    error = None
    for intento in range(1, reintentos + 2):
        t0 = time.time()
        try:
            crudo, tokens = _llamar(renglones, modelo)
        except _FalloAPI as e:
            error = f"{e.codigo} {str(e)[:200]}"
            if e.codigo is None or e.codigo == 429 or e.codigo >= 500:
                time.sleep(5 * intento ** 2)
                continue
            break
        sobre = {
            "modelo": modelo, "entrada": renglones, "intentos": intento,
            "latencia_s": round(time.time() - t0, 2), "crudo": crudo, "tokens": tokens,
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

def _descripciones_distintas(descripciones: list[str | None]) -> tuple[dict[str, int], dict[int, str]]:
    """Las descripciones sin repetir → `(id por clave, descripción por id)`.

    Dos descripciones son la misma si comparten `nucleo.texto.clave`, la que
    usa el resto de stock para decir "el mismo texto"; al modelo va la primera
    tal cual apareció. Las vacías no reciben id: no hay nada que pedir.
    """
    id_por_clave: dict[str, int] = {}
    descripcion_por_id: dict[int, str] = {}
    for descripcion in descripciones:
        if not descripcion or nulo(descripcion):
            continue
        clave_descripcion = clave(descripcion)
        if clave_descripcion not in id_por_clave:
            id_nuevo = len(id_por_clave)
            id_por_clave[clave_descripcion] = id_nuevo
            descripcion_por_id[id_nuevo] = descripcion
    return id_por_clave, descripcion_por_id


def _registrar_llamada(stats: dict, sobre: dict) -> None:
    """Suma a `stats` lo que costó una llamada: si vino del caché, latencia y tokens."""
    stats["llamadas"] += 1
    stats["llamadas_cache"] += sobre.get("cache", False)
    stats["latencia_s"] += sobre.get("latencia_s", 0.0)
    if sobre.get("tokens"):
        stats["tokens_salida"] += sobre["tokens"]["salida"] or 0
        stats["tokens_entrada"] += sobre["tokens"]["entrada"] or 0


def _volver_a_filas_originales(descripciones: list[str | None], id_por_clave: dict[str, int],
                               resueltos: dict[int, dict]) -> list[dict | None]:
    """Los atributos por id → uno por descripción recibida, en su orden.

    Las repetidas comparten el resultado de su id. Las vacías y las que no se
    resolvieron quedan en `None`.
    """
    return [resueltos.get(id_por_clave[clave(descripcion)])
            if descripcion and not nulo(descripcion) else None
            for descripcion in descripciones]


def enriquecer(descripciones: list[str | None], lote: int = LOTE,
               modelo: str = MODELO_ENRIQUECER, refrescar: bool = False) -> dict:
    """Una lista de descripciones → sus atributos, en el mismo orden.

    Devuelve `{"renglones": [dict | None, ...], "avisos": [...], "stats": {...}}`.
    `None` es un renglón que ni el reintento individual resolvió (o una
    descripción vacía). `stats` es lo que mide `scripts/atributos.py`:
    llamadas, reintentos individuales, latencia y tokens.

    Las descripciones repetidas se piden una sola vez (`_descripciones_distintas`).
    """
    id_por_clave, descripcion_por_id = _descripciones_distintas(descripciones)

    resueltos: dict[int, dict] = {}
    avisos: list[str] = []
    stats = {"llamadas": 0, "llamadas_cache": 0, "reintentos_individuales": 0,
             "latencia_s": 0.0, "tokens_salida": 0, "tokens_entrada": 0}

    def pedir(ids: list[int]) -> list[int]:
        """Pide un lote, guarda en `resueltos` lo que volvió bien y devuelve
        los ids que fallaron."""
        sobre = pedir_lote([{"id": id_descripcion, "descripcion": descripcion_por_id[id_descripcion]}
                            for id_descripcion in ids], modelo, refrescar)
        _registrar_llamada(stats, sobre)
        if sobre.get("error"):
            avisos.append(f"lote {ids}: {sobre['error']}")
        ok, fallados, avisos_lote = validar_lote(ids, sobre.get("crudo"))
        resueltos.update(ok)
        avisos.extend(f"lote {ids}: {aviso}" for aviso in avisos_lote)
        return fallados

    fallados_en_lote = []
    for ids in partir(list(descripcion_por_id), lote):
        fallados_en_lote += pedir(ids)

    # En un lote el modelo puede desalinear los ids (devolver el 2 donde iba el
    # 1); en un lote de uno no tiene con qué confundirse. Por eso cada id que
    # falló en su lote se pide otra vez, solo. Con `lote=1` eso ya pasó.
    sin_resolver = fallados_en_lote
    if lote > 1:
        stats["reintentos_individuales"] = len(fallados_en_lote)
        sin_resolver = [id_descripcion for id_descripcion in fallados_en_lote
                        if pedir([id_descripcion])]
    avisos += [f"sin resolver: {descripcion_por_id[id_descripcion]!r}"
               for id_descripcion in sin_resolver]

    stats["latencia_s"] = round(stats["latencia_s"], 2)
    return {"renglones": _volver_a_filas_originales(descripciones, id_por_clave, resueltos),
            "avisos": avisos, "stats": stats}


def enriquecer_factura(id_subida: str, lote: int = LOTE, modelo: str = MODELO_ENRIQUECER,
                       refrescar: bool = False) -> Path:
    """Una factura ya procesada → `data/enriquecido/<id>.json`.

    Con otro modelo que el default va a `<id>__<modelo>.json`, al lado: así
    las corridas de dos modelos sobre una misma factura se pueden comparar y
    ninguna pisa a la otra.

    Lee el `doc` con `subidas.leer_extraccion`, que no importa `llm`. No toca
    `data/facturas/`, ni la base, ni `producto`: a `producto` llega recién
    cuando el usuario confirma, y como él lo dejó.

    Cada renglón lleva `resuelto`: sin eso, uno que el modelo no devolvió
    quedaría igual que uno al que no le encontró nada, todo en null.
    """
    factura = leer_extraccion(id_subida)
    if factura is None:
        raise LookupError(f"no hay una factura procesada con id {id_subida!r}")
    items = factura["doc"]["items"]
    res = enriquecer([it.get("descripcion") for it in items], lote, modelo, refrescar)

    DIR_ENRIQUECIDO.mkdir(parents=True, exist_ok=True)
    nombre = id_subida if modelo == MODELO_ENRIQUECER else f"{id_subida}__{modelo.replace('/', '_')}"
    destino = DIR_ENRIQUECIDO / f"{nombre}.json"
    destino.write_text(json.dumps({
        "id": id_subida, "modelo": modelo, "lote": lote,
        "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
        "renglones": [{"fila": i, "descripcion": it.get("descripcion"),
                       "resuelto": attrs is not None,
                       **(attrs or dict.fromkeys(CAMPOS))}
                      for i, (it, attrs) in enumerate(zip(items, res["renglones"]))],
        "avisos": res["avisos"], "stats": res["stats"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


def leer_enriquecido(id_subida: str) -> dict | None:
    """El `data/enriquecido/<id>.json` del modelo por defecto, o `None`."""
    ruta = DIR_ENRIQUECIDO / f"{id_subida}.json"
    if not ruta.is_file():
        return None
    return json.loads(ruta.read_text(encoding="utf-8"))


def a_atributos(renglon: dict | None) -> dict | None:
    """Un renglón de `data/enriquecido/` → `{tipo, marca, color, contenido}`.

    Es el borde entre el nombre de adentro (`unidad`, el del prompt) y el de
    afuera (`contenido`). `None` si el renglón no se resolvió: no hay
    propuesta, que no es lo mismo que una propuesta toda en null.
    """
    if not renglon or not renglon.get("resuelto"):
        return None
    contenido = renglon.get("unidad")
    if contenido and not contenido.get("valor", 0) > 0:
        contenido = None            # `esquemas.Contenido` exige valor > 0
    return {"tipo": renglon.get("tipo"), "marca": renglon.get("marca"),
            "color": renglon.get("color"), "contenido": contenido}


# Las unidades de `contenido` que cuentan cosas que se pueden vender de a una.
# Gramos, mililitros o metros describen cuánto trae el envase, no cuántos
# envases hay adentro.
UNIDADES_CONTABLES = ("u", "hojas")


def sugerir_factor(atributos: dict | None) -> int | None:
    """El factor que el contenido SUGIERE para el renglón, o `None`.

    `X 100 UND` → 100, `X 20 HJ` → 20. Es sólo una sugerencia, y la pantalla la
    ofrece sin aplicarla: el mismo `X 48 HJS` es un cuaderno que se vende
    entero, y el contenido no dice cuál de los dos casos es. Decide el usuario,
    y lo que decide queda en el alias (`alias.factor`).

    `None` si no hay contenido, si la unidad no cuenta cosas, o si el valor no
    es un entero mayor a 1: el factor es entero, y ×1 no es una sugerencia.
    """
    contenido = (atributos or {}).get("contenido") or {}
    valor = contenido.get("valor")
    if contenido.get("unidad") not in UNIDADES_CONTABLES or valor is None:
        return None
    if valor != int(valor) or valor <= 1:
        return None
    return int(valor)


def avisos_atributos(id_subida: str) -> list[str]:
    """Lo que el usuario tiene que saber de los atributos de esta factura.

    Sale del archivo y no de la excepción del POST, así que el GET lo repite
    igual: el aviso sigue ahí después de recargar la página.
    """
    factura = leer_extraccion(id_subida)
    if factura is None or not factura["doc"]["items"]:
        return []
    enriquecido = leer_enriquecido(id_subida)
    if enriquecido is None:
        return ["No logramos generar los atributos de esta factura: completalos "
                "a mano al confirmar los productos nuevos."]
    faltan = [r for r in enriquecido["renglones"]
              if r.get("descripcion") and not r.get("resuelto")]
    if faltan:
        return [f"No logramos generar los atributos de {len(faltan)} "
                f"renglón{'es' if len(faltan) > 1 else ''}: completalos a mano "
                f"al confirmar si son productos nuevos."]
    return []
