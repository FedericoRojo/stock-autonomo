"""alfa.py — α: un agente LLM con una herramienta de búsqueda, que decide todo.

Etapa 4 del plan de búsqueda conversacional. α es la línea de base de la tesis:
lo que hace la mayoría de los asistentes actuales (ProductAgent). Un LLM con
dos herramientas y un system prompt que dice cuándo preguntar; el código no
decide nada por él.

    buscar(pedido, consulta)   los 10 primeros de `buscar_pedido`, con id,
                               nombre y stock. `pedido` dice a qué pedido de
                               la conversación corresponde la búsqueda: con eso
                               se saben los candidatos de cada pedido.
    contestar(texto, acciones) cierra el turno: el mensaje para el cliente y
                               qué hizo con cada pedido, en las acciones del
                               contrato de `simulacion.py`.

El prompt (4.2, revisado por el usuario el 06/10/2026) lleva las reglas de
producto que ya están en el doc —una pregunta por mensaje, de 2 a 4 opciones
se listan y con más se pregunta, agotado sin alternativas, sin precios— y
ninguna pista sacada de los casos: qué productos encajan y qué preguntar lo
decide el modelo. Sin ejemplos, por decisión del 06/10/2026: cada uno cuesta
tokens en todas las llamadas, y se agregan sólo si el piloto lo pide.

Las herramientas van con el esquema estricto que Groq acepta (probado en 4.1):
todos los campos requeridos y `additionalProperties: false` en cada objeto; un
campo que no aplica va en null (o lista vacía).

El agente (4.3)
--------------
`Alfa` es una instancia por conversación, y cumple el contrato de
`simulacion.py`: `Alfa()(historial) → {texto, acciones, ...}`.

    alfa = Alfa()                      # MODELO_ALFA: Qwen 3.8 27B por Groq
    bucle(caso, alfa, nombre_sistema="alfa", corrida="alfa-1")

En cada turno el modelo recibe `SISTEMA` y la conversación cruda, sólo con los
textos (estado A1): no recuerda nada entre turnos, y si necesita los
candidatos de nuevo, vuelve a buscar. El bucle de un turno:
  - `buscar` corre `buscar_pedido` y le devuelve `[{id, nombre, stock}]`.
    Con `MAX_BUSQUEDAS` búsquedas en el turno, `tool_choice` obliga a `contestar`.
  - `contestar` con argumentos válidos cierra el turno.
  - Un texto suelto, unos argumentos inválidos o una herramienta desconocida
    son una falla: se le devuelve el error y se obliga a `contestar`. Con la
    segunda falla del turno el turno sale con texto vacío, que rompe el
    contrato, y `bucle()` corta por `error_sistema`.

Lo que sí recuerda es el código, para controlar y anotar, nunca para decidir:
`vistos` (todos los ids que devolvieron las búsquedas de la conversación) y
`candidatos` (por pedido, los de su última búsqueda, aunque sea de un turno
anterior). A cada acción le agrega sus `candidatos` —con eso `simular.py`
cuenta las preguntas inútiles—; a `responder`, el `stock` real, si el
`disponible` que declaró no coincide con él (`disponible_falso`) y si el id no
salió de ninguna búsqueda (`id_inventado`); a `listar`, los `ids_inventados`.
Son errores del sistema que se miden, pero no cortan la conversación.

`llamadas_llm` cuenta todas las llamadas del turno, también las del caché: es
lo que costaría en uso real, como en el piso. `latencia_s` suma la de las
llamadas al modelo, no la de la búsqueda (igual que el piso).
"""

from __future__ import annotations

import json
import os

from ..base.entorno import DIR_DATOS  # noqa: I001

from ..base.llm import pedir_herramientas
from .buscar_cliente import buscar_pedido
from .simulacion import _stock, nombre_visible

__all__ = ["SISTEMA", "HERRAMIENTAS", "ACCIONES_ALFA", "MAX_BUSQUEDAS", "K_ALFA",
           "MODELO_ALFA", "MAX_TOKENS_ALFA", "AVISO_SIN_RESPUESTA", "Alfa",
           "validar_contestar"]

MODELO_ALFA = os.environ.get("MODELO_ALFA", "groq:qwen/qwen3.8-27b")
MAX_TOKENS_ALFA = 300   # medido en 4.1: salen entre 40 y 98
DIR_CRUDO = DIR_DATOS / "alfa" / "crudo"

ACCIONES_ALFA = ("responder", "preguntar", "listar", "no_tenemos")
MAX_BUSQUEDAS = 4   # por turno; después, `contestar` forzado
K_ALFA = 10         # candidatos que devuelve `buscar`

SISTEMA = """Atendés el WhatsApp de un local multirubro de Argentina: librería, \
algo de electrónica y juguetería. Los clientes escriben informal y a veces piden \
varios productos en un mismo mensaje. Tu trabajo es identificar qué producto \
quiere cada uno y decirle si está disponible.

Herramientas:
- buscar(pedido, consulta): busca en el catálogo y devuelve hasta 10 productos \
con id, nombre y stock. Buscá cada pedido por separado. Podés reformular la \
consulta y volver a buscar.
- contestar(texto, acciones): termina tu turno. texto es el mensaje que lee el \
cliente; acciones dice qué hiciste con cada pedido del que hablás.

Reglas:
- Nunca nombres ni ofrezcas un producto que no salió de una búsqueda.
- Numerá los pedidos desde 0, en el orden en que el cliente los pidió, y \
mantené esos números en toda la conversación.
- Para cada pedido del que hablás en el mensaje, una acción:
  - responder: un solo producto encaja con lo que pide. Decí si está \
disponible (stock mayor que 0) o agotado en este momento (stock 0). Si está \
agotado, no ofrezcas alternativas.
  - listar: encajan de 2 a 4 productos y no sabés cuál quiere. Mostralos \
numerados en el texto.
  - preguntar: encajan más de 4. Hacé una pregunta que ayude a elegir entre \
ellos.
  - no_tenemos: ninguno de los resultados es lo que pide. La búsqueda siempre \
trae algo: que traiga algo no quiere decir que lo tengamos.
- Resolvé primero los pedidos que están claros. Como mucho una pregunta o una \
lista por mensaje: los otros pedidos que necesiten una quedan para el mensaje \
siguiente y no llevan acción.
- Un pedido que ya resolviste en un mensaje anterior no vuelve a llevar acción.
- El texto y las acciones dicen lo mismo: si el texto pregunta, la acción no es \
responder.
- El cliente puede contestar una lista con el número o con palabras ("la más \
grande").
- Mensajes cortos, en tono de WhatsApp. No hables de precios."""


def _objeto(propiedades: dict) -> dict:
    """Un objeto del esquema estricto: todo requerido, nada de más."""
    return {"type": "object", "properties": propiedades,
            "required": list(propiedades), "additionalProperties": False}


_ACCION = _objeto({
    "pedido": {"type": "integer", "description": "número del pedido, desde 0"},
    "accion": {"type": "string", "enum": list(ACCIONES_ALFA)},
    "producto_id": {"type": ["integer", "null"],
                    "description": "con responder, el id del producto; si no, null"},
    "opciones": {"type": "array", "items": {"type": "integer"},
                 "description": "con listar, los ids de 2 a 4 productos, en el orden en "
                                "que los mostrás; si no, lista vacía"},
    "disponible": {"type": ["boolean", "null"],
                   "description": "con responder, si tiene stock; si no, null"},
})

HERRAMIENTAS = [
    {"type": "function", "function": {
        "name": "buscar", "strict": True,
        "description": "Busca productos del catálogo para un pedido del cliente. Devuelve "
                       "hasta 10, con id, nombre y stock.",
        "parameters": _objeto({
            "pedido": {"type": "integer", "description": "número del pedido, desde 0"},
            "consulta": {"type": "string", "description": "qué buscar, en palabras"},
        })}},
    {"type": "function", "function": {
        "name": "contestar", "strict": True,
        "description": "Termina el turno: el mensaje para el cliente y qué hiciste con "
                       "cada pedido del que hablás.",
        "parameters": _objeto({
            "texto": {"type": "string", "description": "el mensaje que lee el cliente"},
            "acciones": {"type": "array", "items": _ACCION},
        })}},
]

FORZAR_CONTESTAR = {"type": "function", "function": {"name": "contestar"}}
# El aviso de un turno que se rompió por el proveedor (un 400, un 429 que no
# se resolvió) y no por el modelo: `simular.py` los cuenta aparte.
AVISO_SIN_RESPUESTA = "sin respuesta del modelo"


# ---------------------------------------------------------------------------
# validación de lo que pide el modelo
# ---------------------------------------------------------------------------

def _entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _argumentos(crudo) -> tuple[dict | None, list[str]]:
    try:
        args = json.loads(crudo) if isinstance(crudo, str) else crudo
    except json.JSONDecodeError as e:
        return None, [f"argumentos que no son JSON: {e}"]
    if not isinstance(args, dict):
        return None, ["los argumentos tienen que ser un objeto"]
    return args, []


def validar_buscar(crudo) -> tuple[dict | None, list[str]]:
    """Los argumentos de `buscar` → `({pedido, consulta}, errores)`."""
    args, errores = _argumentos(crudo)
    if errores:
        return None, errores
    if not _entero(args.get("pedido")) or args["pedido"] < 0:
        errores.append(f"pedido tiene que ser un entero desde 0: {args.get('pedido')!r}")
    if not isinstance(args.get("consulta"), str) or not args["consulta"].strip():
        errores.append("consulta vacía")
    return (None, errores) if errores else (
        {"pedido": args["pedido"], "consulta": args["consulta"].strip()}, [])


def validar_contestar(crudo) -> tuple[dict | None, list[str]]:
    """Los argumentos de `contestar` → `({texto, acciones}, errores)`.

    Las acciones salen normalizadas a lo que pide el contrato: `responder` con
    `producto_id` y `disponible`, `listar` con `opciones`, y las otras dos
    sólo con `pedido` y `accion`.
    """
    args, errores = _argumentos(crudo)
    if errores:
        return None, errores
    texto = args.get("texto")
    if not isinstance(texto, str) or not texto.strip():
        errores.append("texto vacío")
    acciones = args.get("acciones")
    if not isinstance(acciones, list):
        return None, errores + ["acciones tiene que ser una lista"]
    normalizadas = []
    for a in acciones:
        if not isinstance(a, dict):
            errores.append(f"acción que no es un objeto: {a!r}")
            continue
        pedido, accion = a.get("pedido"), a.get("accion")
        if not _entero(pedido) or pedido < 0:
            errores.append(f"pedido tiene que ser un entero desde 0: {a!r}")
            continue
        if accion not in ACCIONES_ALFA:
            errores.append(f"acción desconocida: {a!r}")
            continue
        n = {"pedido": pedido, "accion": accion}
        if accion == "responder":
            if not _entero(a.get("producto_id")) or not isinstance(a.get("disponible"), bool):
                errores.append(f"responder sin producto_id o sin disponible: {a!r}")
                continue
            n |= {"producto_id": a["producto_id"], "disponible": a["disponible"]}
        elif accion == "listar":
            opciones = a.get("opciones")
            if (not isinstance(opciones, list) or not all(_entero(o) for o in opciones)
                    or not 2 <= len(opciones) <= 4 or len(set(opciones)) != len(opciones)):
                errores.append(f"listar lleva de 2 a 4 opciones distintas: {a!r}")
                continue
            n["opciones"] = list(opciones)
        normalizadas.append(n)
    return (None, errores) if errores else ({"texto": texto.strip(), "acciones": normalizadas}, [])


# ---------------------------------------------------------------------------
# el agente
# ---------------------------------------------------------------------------

def _mensajes(historial: list[dict]) -> list[dict]:
    """`SISTEMA` y la conversación, sólo con los textos (A1)."""
    return [{"role": "system", "content": SISTEMA}] + [
        {"role": "user" if t["rol"] == "cliente" else "assistant", "content": t["texto"]}
        for t in historial]


def _stock_visible(s: float) -> float | int:
    return int(s) if float(s).is_integer() else s


class Alfa:
    """Un LLM con `buscar` y `contestar`, que decide todo. Una instancia por
    conversación: guarda `vistos` y `candidatos` para controlar y anotar.

    `llamar_`, `buscar_` y `stock_` se inyectan en los tests.
    """

    def __init__(self, *, modelo: str | None = None, llamar_=pedir_herramientas,
                 buscar_=buscar_pedido, stock_=_stock, dir_crudo=DIR_CRUDO,
                 max_tokens: int = MAX_TOKENS_ALFA):
        self.modelo = modelo or MODELO_ALFA
        self.llamar_, self.buscar_, self.stock_ = llamar_, buscar_, stock_
        self.dir_crudo, self.max_tokens = dir_crudo, max_tokens
        self.vistos: set[int] = set()
        self.candidatos: dict[int, list[dict]] = {}

    def firma(self, mensajes: list[dict], tool_choice) -> list:
        """Lo que va en la clave del caché: todo lo que cambia la respuesta."""
        return [SISTEMA, HERRAMIENTAS, mensajes, tool_choice, self.max_tokens]

    def __call__(self, historial: list[dict]) -> dict:
        mensajes = _mensajes(historial)
        llamadas, latencia, fallas = 0, 0.0, 0
        uso = {"entrada": 0, "salida": 0}
        busquedas: list[dict] = []
        avisos: list[str] = []

        def salida(texto: str, acciones: list[dict]) -> dict:
            return {"texto": texto, "acciones": acciones, "llamadas_llm": llamadas,
                    "latencia_s": round(latencia, 2), "termina": False,
                    "busquedas": busquedas, "uso": uso, "avisos": avisos}

        forzar = False
        while True:
            tool_choice = (FORZAR_CONTESTAR if forzar or len(busquedas) >= MAX_BUSQUEDAS
                           else "auto")
            sobre = self.llamar_(mensajes, HERRAMIENTAS, tool_choice, self.modelo,
                                 self.dir_crudo, self.firma(mensajes, tool_choice),
                                 max_tokens=self.max_tokens)
            llamadas += 1
            m = sobre.get("mensaje")
            if m is None:
                avisos.append(f"{AVISO_SIN_RESPUESTA}: {sobre.get('error')}")
                return salida("", [])
            latencia += sobre.get("latencia_s") or 0
            for k in uso:
                uso[k] += (sobre.get("uso") or {}).get(k) or 0

            pedidas = m.get("tool_calls") or []
            if m.get("content") or pedidas:
                mensajes.append({"role": "assistant", "content": m.get("content"), **(
                    {"tool_calls": [{"id": c["id"], "type": "function",
                                     "function": {"name": c["nombre"],
                                                  "arguments": c["argumentos"]}}
                                    for c in pedidas]} if pedidas else {})})
            forzada = tool_choice != "auto"
            fallo = None if pedidas else "texto sin llamar a contestar"
            for c in pedidas:
                if c["nombre"] == "contestar":
                    args, errores = validar_contestar(c["argumentos"])
                    if not errores:
                        return salida(args["texto"], self._completar(args["acciones"]))
                    fallo = f"contestar inválido: {'; '.join(errores)}"
                    self._devolver(mensajes, c, {"error": errores})
                elif c["nombre"] == "buscar" and not forzada and len(busquedas) < MAX_BUSQUEDAS:
                    args, errores = validar_buscar(c["argumentos"])
                    if errores:
                        fallo = f"buscar inválido: {'; '.join(errores)}"
                        self._devolver(mensajes, c, {"error": errores})
                    else:
                        self._devolver(mensajes, c, self._buscar(args, busquedas))
                elif c["nombre"] == "buscar":
                    # Más búsquedas que el tope en un mismo mensaje no es falla: la
                    # llamada siguiente ya va forzada. Con `contestar` forzado, sí.
                    if forzada:
                        fallo = "buscar con contestar forzado"
                    self._devolver(mensajes, c, {"error": "no quedan búsquedas en este "
                                                          "turno: contestá"})
                else:
                    fallo = f"herramienta desconocida: {c['nombre']}"
                    self._devolver(mensajes, c, {"error": fallo})
            if fallo:
                avisos.append(fallo)
                fallas += 1
                if fallas > 1:
                    return salida("", [])
                forzar = True

    @staticmethod
    def _devolver(mensajes: list[dict], llamada: dict, resultado) -> None:
        mensajes.append({"role": "tool", "tool_call_id": llamada["id"],
                         "content": json.dumps(resultado, ensure_ascii=False)})

    def _buscar(self, args: dict, busquedas: list[dict]) -> list[dict]:
        cands = self.buscar_({"texto": args["consulta"]}, k=K_ALFA)
        ids = [c["producto_id"] for c in cands]
        stocks = self.stock_(ids) if ids else {}
        self.vistos.update(ids)
        self.candidatos[args["pedido"]] = [{"producto_id": c["producto_id"],
                                            "score": c.get("score")} for c in cands]
        busquedas.append({**args, "ids": ids})
        return [{"id": c["producto_id"], "nombre": nombre_visible(c["nombre"]),
                 "stock": _stock_visible(stocks.get(c["producto_id"], 0))} for c in cands]

    def _completar(self, acciones: list[dict]) -> list[dict]:
        """Lo que agrega el código a cada acción, sin que el modelo decida nada."""
        respondidos = [a["producto_id"] for a in acciones if a["accion"] == "responder"]
        stocks = self.stock_(respondidos) if respondidos else {}
        completas = []
        for a in acciones:
            a = {**a, "candidatos": self.candidatos.get(a["pedido"], [])}
            if a["accion"] == "responder":
                stock = stocks.get(a["producto_id"])
                a |= {"stock": stock,
                      "disponible_falso": stock is not None and a["disponible"] != (stock > 0),
                      "id_inventado": a["producto_id"] not in self.vistos}
            elif a["accion"] == "listar":
                a["ids_inventados"] = [o for o in a["opciones"] if o not in self.vistos]
            completas.append(a)
        return completas
