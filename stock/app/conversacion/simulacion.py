"""simulacion.py — hacer conversar un guion de cliente con un sistema, y anotarlo.

    from app.conversacion.simulacion import bucle, sistema_piso
    bucle(caso, sistema_piso, nombre_sistema="piso", corrida="piso-1", cx=cx)

Etapa 3.3 del plan de búsqueda conversacional. Tres piezas:

El contrato del sistema
-----------------------
Un sistema (el piso ahora; α y β en las etapas 4 y 5) es una función
`sistema(historial) → respuesta`. `historial` es la conversación hasta acá,
`[{rol, texto}]`, y termina en el mensaje del cliente. La respuesta:

    {"texto": "Tengo …, disponible.",
     "acciones": [{"pedido": 0, "accion": "responder", "producto_id": 52,
                   "disponible": True, ...}],
     "llamadas_llm": 1, "latencia_s": 17.9, "termina": True}

`accion` es una de `ACCIONES`. Un agotado es `responder` con `disponible:
False`. `termina` dice que el sistema no tiene nada más que decir. Las métricas
y el corte de la conversación salen de las acciones, no del texto: nadie tiene
que interpretar lo que el sistema escribió. Cada acción puede llevar lo demás
que el registro guarda (texto del pedido, slots, candidatos, opciones, stock).
La respuesta puede traer además `busquedas`, `uso`, `avisos` y `estado` (`EXTRAS`), que
van al detalle del turno, también cuando rompe el contrato.

El cliente: un guion
--------------------
Desde el 06/10/2026 no hay un LLM que haga de cliente: cada caso de
`imagenes/casos_simulador.json` trae `mensajes`, escritos a mano. El primero
abre la conversación y cada respuesta del sistema recibe el siguiente, sin
importar qué dijo: por eso cada mensaje revela lo que distingue al producto y
sirve igual como respuesta a una pregunta, a una lista o a una oferta
equivocada ("la verde pastel"). Reproducible y sin llamadas.

Un objetivo queda resuelto (`resueltos`) cuando el sistema lo responde —con
`responder` y su `producto_id`, disponible o agotado— o, si es inexistente
(`producto_id` null), cuando dice `no_tenemos`.

El bucle
--------
`bucle()` abre la conversación en el registro, anota el primer mensaje del
guion y alterna sistema y guion hasta que pasa una de estas cosas (`motivo`):
todos los objetivos quedaron resueltos, el sistema avisó `termina`, se acabó el
guion, se llegó a `max_turnos` respuestas del sistema, o el sistema rompió el
contrato.

El sistema piso
---------------
`sistema_piso`: `interpretar` → `buscar_pedido` → responde el primer candidato
de cada pedido, con su disponibilidad. Nunca pregunta, y contesta una sola vez.
Es la línea de base contra la que se comparan α y β. Cuenta 1 llamada al LLM
por `interpretar` aunque venga del caché: la métrica es lo que costaría en uso
real, no lo que costó esta corrida.
"""

from __future__ import annotations

import re

from ..base.db import transaccion
from . import registro
from .buscar_cliente import buscar_pedido
from .interpretar import interpretar

__all__ = ["ACCIONES", "MOTIVOS", "MAX_TURNOS", "nombre_visible", "validar_respuesta",
           "detalle_sistema", "resueltos", "bucle", "sistema_piso"]

ACCIONES = ("responder", "preguntar", "listar", "no_tenemos")
MOTIVOS = ("resuelto", "termino_sistema", "sin_guion", "max_turnos", "error_sistema")
EXTRAS = ("busquedas", "uso", "avisos", "estado")   # claves de la respuesta que van al registro si vienen
MAX_TURNOS = 8
K_PISO = 10   # candidatos que el piso guarda en el registro


def nombre_visible(nombre: str) -> str:
    """Sin el número de catálogo que traen los moldes de El Rey (`39 | `) ni
    el punto final, que en "Tengo X. ¿Es ese?" quedaría doble."""
    return re.sub(r"^\d+\s*\|\s*", "", nombre).strip().rstrip(". ")


def validar_respuesta(r) -> list[str]:
    """Lo que está mal en la respuesta de un sistema; vacía si cumple el contrato."""
    if not isinstance(r, dict):
        return ["la respuesta no es un dict"]
    errores = []
    if not isinstance(r.get("texto"), str) or not r["texto"].strip():
        errores.append("sin texto")
    acciones = r.get("acciones")
    if not isinstance(acciones, list):
        return errores + ["acciones tiene que ser una lista"]
    for a in acciones:
        if not isinstance(a, dict) or a.get("accion") not in ACCIONES:
            errores.append(f"acción inválida: {a!r}")
        elif a["accion"] == "responder" and (
                a.get("producto_id") is None or not isinstance(a.get("disponible"), bool)):
            errores.append(f"responder sin producto_id o sin disponible: {a!r}")
        elif a["accion"] == "listar" and not a.get("opciones"):
            errores.append(f"listar sin opciones: {a!r}")
    return errores


def detalle_sistema(r, errores: list[str]) -> tuple[str, dict]:
    """El turno del sistema como se anota en el registro → `(texto, detalle)`.

    Lo usan `bucle()` y el chat (etapa 6.1), así una conversación del celular
    queda igual que una simulada. `errores` es lo que devolvió
    `validar_respuesta(r)`. Lo que un sistema agrega para el registro (`EXTRAS`:
    sus búsquedas, los tokens, las fallas que se recuperaron, el estado) va
    también cuando rompió el contrato.
    """
    extra = {k: r[k] for k in EXTRAS if k in r} if isinstance(r, dict) else {}
    if errores:
        texto = r.get("texto") if isinstance(r, dict) else None
        return texto or "(sin texto)", {"errores": errores, **extra}
    return r["texto"], {"acciones": r["acciones"], "termina": bool(r.get("termina")), **extra}


def resueltos(objetivos: list[dict], acciones: list[dict]) -> list[bool]:
    """Por objetivo, si alguna de las `acciones` (todas las del sistema hasta
    acá) ya lo resolvió: lo respondió, o dijo `no_tenemos` si es inexistente."""
    respondidos = {a.get("producto_id") for a in acciones if a.get("accion") == "responder"}
    no_tenemos = any(a.get("accion") == "no_tenemos" for a in acciones)
    return [no_tenemos if o["producto_id"] is None else o["producto_id"] in respondidos
            for o in objetivos]


def bucle(caso: dict, sistema, *, nombre_sistema: str, corrida: str | None = None,
          max_turnos: int = MAX_TURNOS, cx=None) -> dict:
    """Una conversación entera, anotada turno por turno → su resumen.

    Devuelve `{conversacion_id, motivo, turnos_sistema, llamadas_llm,
    latencia_s, resueltos, turnos}`. `turnos` es lo que se anotó, en la forma
    de `registro.leer()`: las métricas se pueden calcular con esto o con lo
    que quedó en la base, y tienen que dar lo mismo.
    """
    guion, objetivos = caso["mensajes"], caso["objetivos"]
    anotados: list[dict] = []

    def anotar(rol, texto, detalle, llamadas_llm=0, latencia_s=None):
        n = registro.anotar(cid, rol, texto, detalle=detalle, llamadas_llm=llamadas_llm,
                            latencia_s=latencia_s, cx=cx_)
        anotados.append({"n": n, "rol": rol, "texto": texto, "detalle": detalle,
                         "llamadas_llm": llamadas_llm, "latencia_s": latencia_s})

    with transaccion(cx) as cx_:
        cid = registro.abrir(nombre_sistema, corrida=corrida, caso=caso["id"],
                             objetivos=objetivos, cx=cx_)
        historial = [{"rol": "cliente", "texto": guion[0]}]
        anotar("cliente", guion[0], {"guion": 0})
        siguiente, turnos, llamadas, latencia = 1, 0, 0, 0.0
        acciones: list[dict] = []
        motivo = "max_turnos"
        while turnos < max_turnos:
            r = sistema(list(historial))
            errores = validar_respuesta(r)
            if errores:
                anotar("sistema", *detalle_sistema(r, errores))
                motivo = "error_sistema"
                break
            turnos += 1
            llamadas += r.get("llamadas_llm", 0)
            latencia += r.get("latencia_s") or 0
            acciones += r["acciones"]
            anotar("sistema", *detalle_sistema(r, errores),
                   r.get("llamadas_llm", 0), r.get("latencia_s"))
            historial.append({"rol": "sistema", "texto": r["texto"]})

            if all(resueltos(objetivos, acciones)):
                motivo = "resuelto"
                break
            if r.get("termina"):
                motivo = "termino_sistema"
                break
            if siguiente >= len(guion):
                motivo = "sin_guion"
                break
            historial.append({"rol": "cliente", "texto": guion[siguiente]})
            anotar("cliente", guion[siguiente], {"guion": siguiente})
            siguiente += 1
        registro.cerrar(cid, cx=cx_)
    return {"conversacion_id": cid, "motivo": motivo, "turnos_sistema": turnos,
            "llamadas_llm": llamadas, "latencia_s": round(latencia, 2),
            "resueltos": resueltos(objetivos, acciones), "turnos": anotados}


# ---------------------------------------------------------------------------
# sistema piso
# ---------------------------------------------------------------------------

def _stock(ids: list[int], cx=None) -> dict[int, float]:
    with transaccion(cx) as cx_:
        filas = cx_.execute("SELECT id, stock FROM producto WHERE id = ANY(%s)",
                            (ids,)).fetchall()
    return {f["id"]: float(f["stock"]) for f in filas}


def sistema_piso(historial: list[dict], *, modelo: str | None = None,
                 interpretar_=interpretar, buscar_=buscar_pedido, stock_=_stock) -> dict:
    """Responde el primer candidato de cada pedido, con su disponibilidad.

    `modelo` es el de `interpretar` (por ejemplo `groq:qwen/qwen3.8-27b`); sin
    él, el de siempre.
    """
    mensaje = historial[-1]["texto"]
    inter = interpretar_(mensaje) if modelo is None else interpretar_(mensaje, modelo=modelo)
    pedidos = inter.get("pedidos") or [{"texto": mensaje, "tipo": None, "marca": None,
                                        "color": None}]
    resultados = [(p, buscar_(p, k=K_PISO)) for p in pedidos]
    stocks = stock_([c[0]["producto_id"] for _, c in resultados if c])
    lineas, acciones = [], []
    for i, (p, cands) in enumerate(resultados):
        base = {"pedido": i, "texto": p["texto"],
                "slots": {k: p.get(k) for k in ("tipo", "marca", "color")},
                "candidatos": [{"producto_id": c["producto_id"], "score": c["score"]}
                               for c in cands]}
        if not cands:
            lineas.append(f"No encontré {p['texto']}.")
            acciones.append({**base, "accion": "no_tenemos"})
            continue
        top = cands[0]
        stock = stocks.get(top["producto_id"], 0)
        disponible = stock > 0
        nombre = nombre_visible(top["nombre"])
        lineas.append(f"Tengo {nombre}, disponible." if disponible
                      else f"Tengo {nombre}, pero está agotado en este momento.")
        acciones.append({**base, "accion": "responder", "producto_id": top["producto_id"],
                         "disponible": disponible, "stock": stock})
    return {"texto": "\n".join(lineas), "acciones": acciones, "llamadas_llm": 1,
            "latencia_s": inter.get("latencia_s"), "termina": True,
            "avisos": inter.get("avisos", [])}
