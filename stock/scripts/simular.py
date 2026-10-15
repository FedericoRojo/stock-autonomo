"""simular.py — correr los guiones contra un sistema y medir, desde el registro.

    python -m scripts.simular --casos --sistema piso --corrida piso-1
    python -m scripts.simular --casos --sistema piso --corrida piso-1 --modelo groq:qwen/qwen3.8-27b
    python -m scripts.simular --casos --sistema alfa --corrida alfa-1
    python -m scripts.simular --casos --sistema alfa --corrida prueba --solo c03-b,c11
    python -m scripts.simular --casos --sistema beta --corrida beta-1
    python -m scripts.simular --casos --sistema alfa2 --corrida alfa2-piloto --solo c01,c03-b
    python -m scripts.simular --informe --corrida piso-qwen-1,alfa-1
    python -m scripts.simular --informe --corrida piso-qwen-1,alfa-piloto,beta-1 --solo c01,c11
    python -m scripts.simular --ver --corrida alfa-1
    python -m scripts.simular --ver --origen chat --desde 2026-10-08

Etapa 3.4 del plan de búsqueda conversacional, con lo que sumó la 4.4. `--casos`
corre cada guion de `imagenes/casos_simulador.json` con `bucle()`, una
transacción por conversación, y lo deja en `conversacion` / `turno` con la
etiqueta de la corrida. Al final calcula las métricas dos veces —con lo que
tuvo en memoria y con lo que quedó en la base— y avisa si difieren: si
difieren, al registro le falta algo. `--informe` hace sólo la segunda, sobre
una o varias corridas ya guardadas, lado a lado. `--ver` imprime las
conversaciones de una corrida, para mirarlas a ojo.

Una etiqueta de corrida que ya existe no se pisa ni se borra: hay que elegir
otra.

`--ver --origen chat` (etapa 6.3) imprime las conversaciones del chat del
celular, que no tienen corrida ni objetivos, y al final un resumen de lo que se
mide en uso real: la latencia total por respuesta (mediana y máximo), llamadas y
tokens por conversación, y los controles de β.

Qué casos
---------
Por defecto, la mitad: los 16 marcados con `"mitad": true` (decidido el
06/10/2026, para evaluar más rápido). `--todos`, los 32; `--solo`, los que se
pidan, de cualquiera de los 32. `--informe` filtra igual: por defecto mira sólo
las conversaciones de la mitad, así el piso de la etapa 3 (corrido con los 32)
se compara con α sin volver a correrlo; con `--solo`, sólo esos casos (5.4: para
comparar β con los 6 del piloto de α).

Sistemas
--------
`SISTEMAS` tiene fábricas, no funciones: cada caso recibe un sistema nuevo,
porque `Alfa`, `Alfa2` y `Beta` recuerdan su conversación (α2, la transcripción
entera). `--modelo` es el de `interpretar` en el piso, el del agente en α y α2
(por defecto `MODELO_ALFA`) y el de las tres llamadas de β (por defecto
`MODELO_BETA`). En `--ver`, un turno de α2 que borró búsquedas de pedidos
cerrados (etapa 7) lleva la línea `compactó #<pedido> (<n> búsquedas)`.

Métricas (todas salen de las acciones del sistema, nunca del texto)
-------------------------------------------------------------------
Por objetivo:
    acierto       producto: el sistema lo respondió (`responder` con su id) en
                  algún turno. Inexistente: dijo `no_tenemos` y no respondió
                  ningún producto que no fuera de los objetivos.
    turno         en qué respuesta del sistema llegó el acierto (1, 2, …).
    agotado       objetivo agotado: lo respondió con `disponible: false`.
Por conversación:
    preguntas     acciones `preguntar`; inútil si el mismo pedido tiene los
                  mismos candidatos en la respuesta siguiente del sistema.
    no_tenemos falsos   dijo `no_tenemos` en una conversación sin objetivos
                  inexistentes.
    respuestas    cuántas respuestas válidas dio el sistema.
    cortes        conversaciones cortadas por `error_sistema`; aparte, las que
                  se cortaron porque el proveedor no contestó.
    llamadas al LLM, tokens y latencia del sistema, sumados por conversación.
Los controles de α (4.3):
    ids inventados      `id_inventado` de cada `responder` y los
                        `ids_inventados` de cada `listar`.
    disponibles falsos  `disponible_falso`.
Los controles y los tokens los anota sólo un sistema que registra sus búsquedas
y su uso (α y β); para el piso salen None ("—"), no 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from functools import partial
from statistics import median

from app.base.db import SinBaseDeDatos, conexion
from app.conversacion import registro
from app.conversacion.alfa import AVISO_SIN_RESPUESTA, MODELO_ALFA, Alfa
from app.conversacion.alfa2 import Alfa2
from app.conversacion.beta import MODELO_BETA, Beta
from app.conversacion.simulacion import bucle, nombre_visible, sistema_piso
from scripts.catalogo import DIR_IMAGENES

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUTA_CASOS = DIR_IMAGENES / "casos_simulador.json"

# sistema → fábrica(modelo) → un sistema nuevo, para una conversación
SISTEMAS = {
    "piso": lambda modelo: partial(sistema_piso, modelo=modelo) if modelo else sistema_piso,
    "alfa": lambda modelo: Alfa(modelo=modelo),
    "alfa2": lambda modelo: Alfa2(modelo=modelo),
    "beta": lambda modelo: Beta(modelo=modelo),
}


def nombre_sistema(sistema: str, modelo: str | None) -> str:
    """Lo que queda en `conversacion.sistema`. α y α2 llevan siempre su modelo."""
    if sistema in ("alfa", "alfa2"):
        return f"{sistema}:{modelo or MODELO_ALFA}"
    if sistema == "beta":
        return f"beta:{modelo or MODELO_BETA}"
    return f"{sistema}:{modelo}" if modelo else sistema


def cargar_casos(ruta=RUTA_CASOS) -> list[dict]:
    return json.loads(ruta.read_text(encoding="utf-8"))


def seleccionar(casos: list[dict], solo: set[str] | None = None,
                todos: bool = False) -> tuple[list[dict], list[str]]:
    """Los casos a correr y los ids pedidos con `solo` que no existen."""
    if solo:
        elegidos = [c for c in casos if c["id"] in solo]
        return elegidos, sorted(solo - {c["id"] for c in casos})
    return (casos if todos else [c for c in casos if c.get("mitad")]), []


def de_la_mitad(convs: list[dict], casos: list[dict]) -> list[dict]:
    mitad = {c["id"] for c in casos if c.get("mitad")}
    return [c for c in convs if c["caso"] in mitad]


def elegir(convs: list[dict], casos: list[dict], todos: bool = False,
           solo: set[str] | None = None) -> list[dict]:
    """Las conversaciones que mira `--informe`: las de `solo`, todas, o la mitad."""
    if solo:
        return [c for c in convs if c["caso"] in solo]
    return convs if todos else de_la_mitad(convs, casos)


# ---------------------------------------------------------------------------
# Métricas: puras, sobre conversaciones en la forma de `registro.leer()`
# ---------------------------------------------------------------------------

def _acciones_por_turno(conv: dict) -> list[list[dict]]:
    """Las acciones de cada respuesta del sistema, en orden (sin las que fallaron)."""
    return [t["detalle"].get("acciones", []) for t in conv["turnos"]
            if t["rol"] == "sistema" and t["detalle"] and "acciones" in t["detalle"]]


def _detalles_sistema(conv: dict) -> list[dict]:
    return [t["detalle"] or {} for t in conv["turnos"] if t["rol"] == "sistema"]


def por_objetivo(conv: dict) -> list[dict]:
    """Por cada objetivo: `{producto_id, agotado, acierto, turno, agotado_ok}`."""
    turnos = _acciones_por_turno(conv)
    ids_objetivo = {o["producto_id"] for o in conv["objetivos"]}
    salida = []
    for o in conv["objetivos"]:
        turno = agotado_ok = None
        for i, acciones in enumerate(turnos, 1):
            if o["producto_id"] is None:
                otros = any(a["accion"] == "responder" and a.get("producto_id") not in ids_objetivo
                            for a in acciones)
                if any(a["accion"] == "no_tenemos" for a in acciones) and not otros:
                    turno = turno or i
            else:
                propias = [a for a in acciones if a["accion"] == "responder"
                           and a.get("producto_id") == o["producto_id"]]
                if propias:
                    turno = turno or i
                    if o.get("agotado"):
                        agotado_ok = agotado_ok or any(a.get("disponible") is False
                                                       for a in propias)
        if o["producto_id"] is None:
            # Un producto ofrecido después del "no lo tenemos" también lo arruina.
            todos = [a for acciones in turnos for a in acciones]
            if any(a["accion"] == "responder" and a.get("producto_id") not in ids_objetivo
                   for a in todos):
                turno = None
        salida.append({"producto_id": o["producto_id"], "agotado": bool(o.get("agotado")),
                       "acierto": turno is not None, "turno": turno,
                       "agotado_ok": bool(agotado_ok) if o.get("agotado") else None})
    return salida


def preguntas(conv: dict) -> tuple[int, int]:
    """(preguntas, inútiles): inútil si el pedido sigue con los mismos candidatos."""
    turnos = _acciones_por_turno(conv)
    total = inutiles = 0
    for i, acciones in enumerate(turnos):
        for a in acciones:
            if a["accion"] != "preguntar":
                continue
            total += 1
            if i + 1 < len(turnos):
                despues = [b for b in turnos[i + 1] if b.get("pedido") == a.get("pedido")]
                antes = {c["producto_id"] for c in a.get("candidatos", [])}
                if despues and {c["producto_id"] for c in despues[0].get("candidatos", [])} == antes:
                    inutiles += 1
    return total, inutiles


def controles(conv: dict) -> tuple[int, int]:
    """(ids inventados, disponibles falsos) de una conversación de α."""
    inventados = falsos = 0
    for acciones in _acciones_por_turno(conv):
        for a in acciones:
            inventados += bool(a.get("id_inventado")) + len(a.get("ids_inventados") or [])
            falsos += bool(a.get("disponible_falso"))
    return inventados, falsos


def corte(conv: dict) -> str | None:
    """`"proveedor"` o `"sistema"` si la conversación se cortó por `error_sistema`."""
    for d in _detalles_sistema(conv):
        if "errores" in d:
            sin_respuesta = any(str(a).startswith(AVISO_SIN_RESPUESTA)
                                for a in d.get("avisos") or [])
            return "proveedor" if sin_respuesta else "sistema"
    return None


def metricas(convs: list[dict], dificultades: dict[str, str]) -> dict:
    """Las métricas de una corrida. `dificultades`: id de caso → dificultad."""
    por_dif = defaultdict(lambda: {"objetivos": 0, "aciertos": 0, "turnos": []})
    agotados = agotados_ok = inexistentes = inexistentes_ok = 0
    n_preg = n_inutiles = no_tenemos_falsos = 0
    n_inventados = n_falsos = 0
    cortes = {"sistema": 0, "proveedor": 0}
    llamadas, latencias, respuestas, entrada, salida = [], [], [], [], []
    con_controles = con_uso = False
    for conv in convs:
        dif = dificultades.get(conv["caso"], "?")
        objs = por_objetivo(conv)
        for o in objs:
            d = por_dif[dif]
            d["objetivos"] += 1
            if o["acierto"]:
                d["aciertos"] += 1
                d["turnos"].append(o["turno"])
            if o["agotado"]:
                agotados += 1
                agotados_ok += bool(o["agotado_ok"])
            if o["producto_id"] is None:
                inexistentes += 1
                inexistentes_ok += o["acierto"]
        p, u = preguntas(conv)
        n_preg, n_inutiles = n_preg + p, n_inutiles + u
        hay_inexistente = any(o["producto_id"] is None for o in conv["objetivos"])
        dijo_no = any(a["accion"] == "no_tenemos" for acc in _acciones_por_turno(conv)
                      for a in acc)
        no_tenemos_falsos += dijo_no and not hay_inexistente
        sistema = [t for t in conv["turnos"] if t["rol"] == "sistema"]
        llamadas.append(sum(t["llamadas_llm"] or 0 for t in sistema))
        latencias.append(sum(float(t["latencia_s"] or 0) for t in sistema))
        respuestas.append(len(_acciones_por_turno(conv)))
        detalles = _detalles_sistema(conv)
        con_controles = con_controles or any("busquedas" in d for d in detalles)
        con_uso = con_uso or any("uso" in d for d in detalles)
        i, f = controles(conv)
        n_inventados, n_falsos = n_inventados + i, n_falsos + f
        entrada.append(sum((d.get("uso") or {}).get("entrada") or 0 for d in detalles))
        salida.append(sum((d.get("uso") or {}).get("salida") or 0 for d in detalles))
        if (c := corte(conv)) is not None:
            cortes[c] += 1

    def media(xs):
        return round(sum(xs) / len(xs), 2) if xs else None

    total = {"objetivos": sum(d["objetivos"] for d in por_dif.values()),
             "aciertos": sum(d["aciertos"] for d in por_dif.values()),
             "turnos": [t for d in por_dif.values() for t in d["turnos"]]}
    return {
        "por_dificultad": {k: {"objetivos": d["objetivos"], "aciertos": d["aciertos"],
                               "turnos_medios": media(d["turnos"])}
                           for k, d in sorted(por_dif.items())},
        "total": {"objetivos": total["objetivos"], "aciertos": total["aciertos"],
                  "turnos_medios": media(total["turnos"])},
        "preguntas": n_preg, "preguntas_inutiles": n_inutiles,
        "no_tenemos": [inexistentes_ok, inexistentes],
        "agotado": [agotados_ok, agotados],
        "no_tenemos_falsos": no_tenemos_falsos,
        "ids_inventados": n_inventados if con_controles else None,
        "disponibles_falsos": n_falsos if con_controles else None,
        "cortes": cortes,
        "conversaciones": len(convs),
        "respuestas_media": media(respuestas),
        "llamadas_llm_media": media(llamadas),
        "tokens_media": [media(entrada), media(salida)] if con_uso else None,
        "latencia_s_media": media(latencias),
    }


def _o_raya(v) -> str:
    return "—" if v is None else str(v)


def imprimir(ms: dict[str, dict]) -> None:
    """Las métricas de una o varias corridas, una columna por corrida."""
    ancho = max(18, *(len(n) + 2 for n in ms))

    def fila(etiqueta, celdas):
        print(f"{etiqueta:<28}" + "".join(f"{c:>{ancho}}" for c in celdas))

    def aciertos(d):
        if d is None:
            return "—"
        t = d["turnos_medios"]
        return f"{d['aciertos']}/{d['objetivos']}" + (f" · t{t}" if t is not None else "")

    print()
    fila("", list(ms))
    print("aciertos / objetivos · turno medio del acierto")
    for dif in sorted({k for m in ms.values() for k in m["por_dificultad"]}):
        fila(f"  {dif}", [aciertos(m["por_dificultad"].get(dif)) for m in ms.values()])
    fila("  total", [aciertos(m["total"]) for m in ms.values()])
    print()
    filas = [
        ('"no lo tenemos"', lambda m: f"{m['no_tenemos'][0]} de {m['no_tenemos'][1]}"),
        ("agotado", lambda m: f"{m['agotado'][0]} de {m['agotado'][1]}"),
        ('"no lo tenemos" falsos', lambda m: str(m["no_tenemos_falsos"])),
        ("preguntas (inútiles)", lambda m: f"{m['preguntas']} ({m['preguntas_inutiles']})"),
        ("ids inventados", lambda m: _o_raya(m["ids_inventados"])),
        ("disponibles falsos", lambda m: _o_raya(m["disponibles_falsos"])),
        ("cortes (del proveedor)",
         lambda m: f"{sum(m['cortes'].values())} ({m['cortes']['proveedor']})"),
        ("conversaciones", lambda m: str(m["conversaciones"])),
        ("por conversación:", lambda m: ""),
        ("  respuestas", lambda m: _o_raya(m["respuestas_media"])),
        ("  llamadas al LLM", lambda m: _o_raya(m["llamadas_llm_media"])),
        ("  tokens entrada / salida",
         lambda m: "—" if m["tokens_media"] is None else
         f"{m['tokens_media'][0]:g} / {m['tokens_media'][1]:g}"),
        ("  latencia del sistema (s)", lambda m: _o_raya(m["latencia_s_media"])),
    ]
    for etiqueta, celda in filas:
        fila(etiqueta, [celda(m) for m in ms.values()])


# ---------------------------------------------------------------------------
# Correr, leer y ver
# ---------------------------------------------------------------------------

def _leer_corrida(cx, corrida: str) -> list[dict]:
    ids = [f["id"] for f in cx.execute(
        "SELECT id FROM conversacion WHERE corrida = %s ORDER BY id", (corrida,)).fetchall()]
    return [registro.leer(i, cx=cx) for i in ids]


def _leer_chats(cx, desde: str | None = None) -> list[dict]:
    """Las conversaciones del chat del celular (etapa 6), opcionalmente desde una fecha."""
    sql, params = "SELECT id FROM conversacion WHERE origen = 'chat'", []
    if desde:
        sql, params = sql + " AND creada >= %s::date", [desde]
    ids = [f["id"] for f in cx.execute(sql + " ORDER BY id", params).fetchall()]
    return [registro.leer(i, cx=cx) for i in ids]


def resumen_chats(convs: list[dict]) -> dict:
    """Lo que se mide del chat en uso real (6.3), sobre las conversaciones de `--ver`.

    `latencia_total_s` es la que anota el chat: β de punta a punta (LLM,
    embeddings y búsqueda), por respuesta. Las llamadas y los tokens van por
    conversación, como en `metricas()`.
    """
    latencias, llamadas, entrada, salida = [], [], [], []
    inventados = falsos = errores = avisos = 0
    for conv in convs:
        detalles = _detalles_sistema(conv)
        latencias += [d["latencia_total_s"] for d in detalles
                      if d.get("latencia_total_s") is not None and "acciones" in d]
        llamadas.append(sum(t["llamadas_llm"] or 0 for t in conv["turnos"]
                            if t["rol"] == "sistema"))
        entrada.append(sum((d.get("uso") or {}).get("entrada") or 0 for d in detalles))
        salida.append(sum((d.get("uso") or {}).get("salida") or 0 for d in detalles))
        i, f = controles(conv)
        inventados, falsos = inventados + i, falsos + f
        errores += sum("errores" in d for d in detalles)
        avisos += sum(len(d.get("avisos") or []) for d in detalles)

    def media(xs, decimales):
        return round(sum(xs) / len(xs), decimales) if xs else None

    return {"conversaciones": len(convs), "respuestas": len(latencias),
            "latencia_mediana": round(median(latencias), 2) if latencias else None,
            "latencia_maxima": max(latencias) if latencias else None,
            "llamadas": media(llamadas, 1), "tokens_entrada": media(entrada, None),
            "tokens_salida": media(salida, None), "ids_inventados": inventados,
            "disponibles_falsos": falsos, "errores_contrato": errores, "avisos": avisos}


def imprimir_resumen_chats(r: dict) -> None:
    print(f"\nResumen: {r['conversaciones']} conversaciones, "
          f"{r['respuestas']} respuestas del sistema")
    print(f"  latencia total por respuesta: mediana {_o_raya(r['latencia_mediana'])} s, "
          f"máximo {_o_raya(r['latencia_maxima'])} s")
    print(f"  por conversación: {_o_raya(r['llamadas'])} llamadas, tokens "
          f"{_o_raya(r['tokens_entrada'])} / {_o_raya(r['tokens_salida'])}")
    print(f"  ids inventados {r['ids_inventados']} · disponibles falsos "
          f"{r['disponibles_falsos']} · errores de contrato {r['errores_contrato']} · "
          f"avisos {r['avisos']}")


def correr(sistema: str, corrida: str, modelo: str | None, solo: set[str] | None,
           todos: bool = False) -> int:
    casos, faltan = seleccionar(cargar_casos(), solo, todos)
    if faltan:
        print(f"casos que no existen: {faltan}")
        return 2
    dificultades = {c["id"]: c["dificultad"] for c in cargar_casos()}
    with conexion() as cx:
        if cx.execute("SELECT 1 FROM conversacion WHERE corrida = %s LIMIT 1",
                      (corrida,)).fetchone():
            print(f"la corrida {corrida!r} ya existe; elegí otra etiqueta")
            return 2
    nombre = nombre_sistema(sistema, modelo)
    cuales = "elegidos" if solo else "todos" if todos else "la mitad"
    print(f"{nombre}, corrida {corrida}: {len(casos)} casos ({cuales})", flush=True)
    en_memoria, motivos = [], defaultdict(int)
    for c in casos:
        with conexion() as cx:
            r = bucle(c, SISTEMAS[sistema](modelo), nombre_sistema=nombre, corrida=corrida,
                      cx=cx)
        motivos[r["motivo"]] += 1
        en_memoria.append({"caso": c["id"], "objetivos": c["objetivos"], "turnos": r["turnos"]})
        objs = por_objetivo(en_memoria[-1])
        marca = " ".join("ok" if o["acierto"] else "--" for o in objs)
        print(f"{c['id']:<7} {marca:<6} {r['motivo']:<16} {r['turnos_sistema']} turno(s)  "
              f"{r['llamadas_llm']:>2} llamadas  {r['latencia_s']:>6} s", flush=True)
    print("\nmotivos de corte: " + ", ".join(f"{k} {v}" for k, v in sorted(motivos.items())))
    m = metricas(en_memoria, dificultades)
    imprimir({corrida: m})
    with conexion() as cx:
        guardadas = _leer_corrida(cx, corrida)
    desde_base = metricas(guardadas, dificultades)
    print("\nregistro: " + ("las métricas leídas de la base coinciden con las de la corrida"
                            if desde_base == m else "¡DIFIEREN de las de la corrida!"))
    return 0 if desde_base == m else 1


def informe(corridas: list[str], todos: bool = False, solo: set[str] | None = None) -> int:
    casos = cargar_casos()
    dificultades = {c["id"]: c["dificultad"] for c in casos}
    ms = {}
    with conexion() as cx:
        for corrida in corridas:
            convs = _leer_corrida(cx, corrida)
            if not convs:
                print(f"no hay conversaciones con la corrida {corrida!r}")
                return 1
            sistemas = sorted({c["sistema"] for c in convs})
            convs = elegir(convs, casos, todos, solo)
            cuales = " elegidas" if solo else "" if todos else " de la mitad"
            print(f"{corrida}: {', '.join(sistemas)}, {len(convs)} conversaciones{cuales}")
            ms[corrida] = metricas(convs, dificultades)
    imprimir(ms)
    return 0


def _nombres(cx, ids: set[int]) -> dict[int, str]:
    filas = cx.execute("SELECT id, nombre FROM producto WHERE id = ANY(%s)",
                       (sorted(ids),)).fetchall()
    return {f["id"]: nombre_visible(f["nombre"]) for f in filas}


def _ids_de(conv: dict) -> set[int]:
    ids = {o["producto_id"] for o in conv["objetivos"] or [] if o["producto_id"] is not None}
    for acciones in _acciones_por_turno(conv):
        for a in acciones:
            ids |= {a["producto_id"]} if a.get("producto_id") is not None else set()
            ids |= set(a.get("opciones") or [])
    return ids


def _accion_legible(a: dict, nombres: dict[int, str]) -> str:
    def prod(i):
        return f"{i} {nombres.get(i, '¿?')}"

    linea = f"#{a.get('pedido')} {a['accion']}"
    if a["accion"] == "responder":
        linea += (f" {prod(a['producto_id'])} — "
                  f"{'disponible' if a.get('disponible') else 'agotado'}")
        if "stock" in a:
            linea += f" (stock {_o_raya(a['stock'])})"
        if a.get("id_inventado"):
            linea += " [ID INVENTADO]"
        if a.get("disponible_falso"):
            linea += " [DISPONIBLE FALSO]"
    elif a["accion"] == "listar":
        linea += ": " + "; ".join(prod(o) for o in a.get("opciones") or [])
        if a.get("ids_inventados"):
            linea += f" [IDS INVENTADOS {a['ids_inventados']}]"
    return linea + f"   ({len(a.get('candidatos') or [])} candidatos)"


def _compactados(detalle: dict) -> list[str]:
    """Las líneas de `--ver` para lo que α2 compactó en el turno (etapa 7). El
    `estado` de β trae otra cosa y no da ninguna."""
    estado = detalle.get("estado") or {}
    return [f"compactó #{c['pedido']} ({c['busquedas']} "
            f"{'búsqueda' if c['busquedas'] == 1 else 'búsquedas'})"
            for c in estado.get("compactados") or []]


def ver(corrida: str | None, solo: set[str] | None = None, *, chat: bool = False,
        desde: str | None = None) -> int:
    """Las conversaciones de una corrida, o las del chat (`chat=True`), turno por turno.

    Las del chat no tienen objetivos —nadie sabe qué buscaba el cliente—, así
    que no llevan la línea de acierto; al final va `resumen_chats()`.
    """
    dificultades = {c["id"]: c["dificultad"] for c in cargar_casos()}
    with conexion() as cx:
        if chat:
            convs = _leer_chats(cx, desde)
        else:
            convs = [c for c in _leer_corrida(cx, corrida) if not solo or c["caso"] in solo]
        if not convs:
            print("no hay conversaciones del chat" + (f" desde {desde}" if desde else "")
                  if chat else f"no hay conversaciones con la corrida {corrida!r}")
            return 1
        nombres = _nombres(cx, set().union(*(_ids_de(c) for c in convs)))
    for conv in convs:
        if conv["objetivos"] is None:
            print(f"\n=== chat · conversación {conv['id']} · {conv['sistema']} · "
                  f"{conv['creada']:%d/%m %H:%M}")
            objs = []
        else:
            print(f"\n=== {conv['caso']} ({dificultades.get(conv['caso'], '?')}) · "
                  f"conversación {conv['id']} · {conv['sistema']}")
            objs = por_objetivo(conv)
        for o, r in zip(conv["objetivos"] or [], objs):
            quiere = (f"{o['producto_id']} {nombres.get(o['producto_id'], '¿?')}"
                      if o["producto_id"] is not None else f"(no existe) {o['descripcion']}")
            agotado = ", agotado" if o.get("agotado") else ""
            print(f"    objetivo: {quiere}{agotado} → "
                  f"{'ACIERTO en el turno ' + str(r['turno']) if r['acierto'] else 'falla'}")
        for t in conv["turnos"]:
            d = t["detalle"] or {}
            if t["rol"] == "cliente":
                print(f"  cliente: {t['texto']}")
                continue
            print(f"  sistema: {t['texto']}")
            for b in d.get("busquedas") or []:
                consulta = b.get("consulta", b.get("texto"))   # α anota `consulta`; β, `texto`
                print(f"      buscar #{b['pedido']} \"{consulta}\" → {b['ids']}")
            for a in d.get("acciones") or []:
                print(f"      {_accion_legible(a, nombres)}")
            for linea in _compactados(d):
                print(f"      {linea}")
            for av in d.get("avisos") or []:
                print(f"      aviso: {av}")
            for e in d.get("errores") or []:
                print(f"      ERROR: {e}")
            uso = d.get("uso")
            total = d.get("latencia_total_s")
            print(f"      {t['llamadas_llm']} llamada(s), {_o_raya(t['latencia_s'])} s"
                  + (" de LLM, " + f"{total} s en total" if total is not None else "")
                  + (f", tokens {uso['entrada']} / {uso['salida']}" if uso else ""))
    if chat:
        imprimir_resumen_chats(resumen_chats(convs))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("--casos", action="store_true", help="correr los guiones")
    modo.add_argument("--informe", action="store_true",
                      help="medir corridas guardadas, lado a lado")
    modo.add_argument("--ver", action="store_true", help="imprimir las conversaciones")
    ap.add_argument("--sistema", choices=sorted(SISTEMAS), default="piso")
    ap.add_argument("--corrida",
                    help="etiqueta de la corrida, p. ej. alfa-1; con --informe, varias "
                         "separadas por coma. Obligatoria salvo con --ver --origen chat")
    ap.add_argument("--origen", choices=["chat"],
                    help="con --ver: las conversaciones del chat del celular, en vez de "
                         "una corrida")
    ap.add_argument("--desde", help="con --ver --origen chat: desde esta fecha (2026-10-08)")
    ap.add_argument("--modelo", help="el de interpretar en el piso, el del agente en alfa "
                                     "y alfa2, "
                                     "el de beta (p. ej. groq:qwen/qwen3.8-27b)")
    ap.add_argument("--solo", help="ids de casos separados por coma")
    ap.add_argument("--todos", action="store_true",
                    help="los 32 casos, no sólo la mitad")
    a = ap.parse_args(argv)
    chat = a.origen == "chat"
    if chat and not a.ver:
        ap.error("--origen chat va sólo con --ver")
    if chat and a.corrida:
        ap.error("--origen chat no lleva --corrida")
    if a.desde and not chat:
        ap.error("--desde va sólo con --ver --origen chat")
    if not chat and not a.corrida:
        ap.error("falta --corrida (salvo con --ver --origen chat)")
    solo = set(a.solo.split(",")) if a.solo else None
    try:
        if a.casos:
            return correr(a.sistema, a.corrida, a.modelo, solo, a.todos)
        if a.informe:
            return informe(a.corrida.split(","), a.todos, solo)
        return ver(a.corrida, solo, chat=chat, desde=a.desde)
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
