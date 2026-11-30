"""filtrar.py — ¿el filtro de candidatos deja el objetivo y descarta lo inexistente?

    python -m scripts.filtrar                      la mitad (16 casos)
    python -m scripts.filtrar --todos              los 32
    python -m scripts.filtrar --solo c03-b,c11

Es la medición de la etapa 5.2 del plan de búsqueda conversacional, sin
conversación: los guiones de `imagenes/casos_simulador.json` se usan como
textos sueltos, sin β.

Por caso:
  1. Primer mensaje: `interpretar` (Qwen, el mismo del piso, así que viene del
     caché), `buscar_pedido` híbrido con k=10 por pedido, y `filtrar` con el
     texto del pedido.
  2. Guion entero: el texto del pedido más los mensajes siguientes del guion,
     con `unir()` ("cartulina verde / la verde pastel"), filtrando el MISMO
     top-10. En los casos de varios productos cada pedido recibe los mensajes
     enteros: asignar cada parte a su pedido es la etapa 5.3.

Cada objetivo se asocia al primer pedido en cuyo top-10 aparece; si no está
en ningún top-10, el filtro no puede rescatarlo y se cuenta aparte.

Se mide:
  sobrevive   el objetivo sigue después del filtro (primer mensaje), cuando
              estaba en el top-10.
  vacío       los inexistentes: todos sus pedidos quedan sin candidatos.
  cuántos     candidatos por pedido después del filtro: 0 / 1 / 2–4 / 5+.
  guion       con el guion entero, el objetivo queda solo, en una lista de 2 a
              4, entre 5 o más, o se pierde.

Lee la base y no escribe nada. Las llamadas quedan en el caché de
`data/filtrar/crudo/` (y las de interpretar en el suyo): correrlo de nuevo no
las repite.
"""

from __future__ import annotations

import argparse
import statistics
import sys

from app.base.db import SinBaseDeDatos, conexion
from app.conversacion.buscar_cliente import buscar_pedido
from app.conversacion.filtrar import MODELO_FILTRAR, filtrar, unir
from app.conversacion.interpretar import interpretar
from app.conversacion.simulacion import nombre_visible
from scripts.simular import cargar_casos, seleccionar

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

K = 10
MODELO_INTERPRETAR = "groq:qwen/qwen3.8-27b"   # el del piso (piso-qwen-1)
TRAMOS = ("0", "1", "2–4", "5+")


def tramo(n: int) -> str:
    return "0" if n == 0 else "1" if n == 1 else "2–4" if n <= 4 else "5+"


def destino(objetivo: int, encajan: list[int] | None) -> str:
    """Dónde quedó el objetivo con el guion entero: solo, lista, 5+ o perdido."""
    if not encajan or objetivo not in encajan:
        return "perdido"
    return {"1": "solo", "2–4": "lista", "5+": "5+"}[tramo(len(encajan))]


def asociar(objetivo: int, pedidos: list[dict]) -> int | None:
    """El índice del primer pedido en cuyo top-10 está el objetivo."""
    for i, p in enumerate(pedidos):
        if objetivo in [c["producto_id"] for c in p["top"]]:
            return i
    return None


def correr_caso(caso: dict, cx) -> dict:
    """Un caso → sus pedidos (top-10 y filtros) y el resultado por objetivo."""
    inter = interpretar(caso["mensajes"][0], modelo=MODELO_INTERPRETAR)
    textos = inter.get("pedidos") or [{"texto": caso["mensajes"][0]}]
    pedidos, llamadas = [], []
    for t in textos:
        top = buscar_pedido(t, k=K, cx=cx)
        primero = filtrar(t["texto"], top)
        acumulado = unir([t["texto"], *caso["mensajes"][1:]])
        guion = filtrar(acumulado, top) if len(caso["mensajes"]) > 1 else primero
        llamadas += [primero, guion] if guion is not primero else [primero]
        pedidos.append({"texto": t["texto"], "acumulado": acumulado, "top": top,
                        "primero": primero, "guion": guion})
    objetivos = []
    for o in caso["objetivos"]:
        pid = o["producto_id"]
        if pid is None:
            objetivos.append({"producto_id": None, "inexistente": True,
                              "vacio_primero": all(p["primero"]["encajan"] == []
                                                   for p in pedidos),
                              "vacio_guion": all(p["guion"]["encajan"] == []
                                                 for p in pedidos)})
            continue
        i = asociar(pid, pedidos)
        r = {"producto_id": pid, "inexistente": False, "pedido": i}
        if i is not None:
            p = pedidos[i]
            r["rank"] = [c["producto_id"] for c in p["top"]].index(pid) + 1
            r["sobrevive"] = pid in (p["primero"]["encajan"] or [])
            r["guion"] = destino(pid, p["guion"]["encajan"])
        objetivos.append(r)
    return {"caso": caso["id"], "dificultad": caso.get("dificultad"),
            "pedidos": pedidos, "objetivos": objetivos, "llamadas": llamadas}


# ---------------------------------------------------------------------------
# impresión
# ---------------------------------------------------------------------------

def _lista(ids: list[int] | None, nombres: dict[int, str], objetivo: int | None) -> str:
    if ids is None:
        return "SIN RESPUESTA"
    if not ids:
        return "(vacío)"
    return "; ".join(("★ " if i == objetivo else "") + f"{i} {nombres[i]}" for i in ids)


def imprimir_caso(r: dict) -> None:
    print(f"\n── {r['caso']} ({r['dificultad']})")
    nombres = {c["producto_id"]: nombre_visible(c["nombre"])
               for p in r["pedidos"] for c in p["top"]}
    objetivos = {o["pedido"]: o["producto_id"] for o in r["objetivos"]
                 if not o["inexistente"] and o.get("pedido") is not None}
    for i, p in enumerate(r["pedidos"]):
        obj = objetivos.get(i)
        top = ", ".join(("★" if c["producto_id"] == obj else "") + str(c["producto_id"])
                        for c in p["top"])
        print(f"  pedido {i}: {p['texto']!r}   top-10: {top}")
        print(f"    1º mensaje  [{len(p['primero']['encajan'] or [])}] "
              f"{_lista(p['primero']['encajan'], nombres, obj)}")
        if p["guion"] is not p["primero"]:
            print(f"    guion       [{len(p['guion']['encajan'] or [])}] "
                  f"{_lista(p['guion']['encajan'], nombres, obj)}")
            print(f"                {p['acumulado']!r}")
        for f in ("primero", "guion"):
            for a in p[f]["avisos"]:
                print(f"    aviso ({f}): {a}")
    for o in r["objetivos"]:
        if o["inexistente"]:
            print(f"  inexistente: vacío con el 1º mensaje {'sí' if o['vacio_primero'] else 'NO'}"
                  f", con el guion {'sí' if o['vacio_guion'] else 'NO'}")
        elif o.get("pedido") is None:
            print(f"  objetivo {o['producto_id']}: fuera del top-10")
        else:
            print(f"  objetivo {o['producto_id']} (puesto {o['rank']}): "
                  f"{'sobrevive' if o['sobrevive'] else 'DESCARTADO'} con el 1º mensaje, "
                  f"{o['guion']} con el guion")


def resumen(rs: list[dict]) -> None:
    objs = [o for r in rs for o in r["objetivos"] if not o["inexistente"]]
    en_top = [o for o in objs if o.get("pedido") is not None]
    inex = [o for r in rs for o in r["objetivos"] if o["inexistente"]]
    sobreviven = sum(o["sobrevive"] for o in en_top)
    print(f"\n{'=' * 72}\nResumen — {len(rs)} casos, filtro {MODELO_FILTRAR}")
    print(f"  objetivos: {len(objs)}, en el top-10: {len(en_top)}")
    print(f"  sobreviven al filtro (1º mensaje): {sobreviven} de {len(en_top)}"
          + (f" ({100 * sobreviven / len(en_top):.0f}%)" if en_top else ""))
    print(f"  inexistentes vacíos: 1º mensaje {sum(o['vacio_primero'] for o in inex)} "
          f"de {len(inex)}, guion {sum(o['vacio_guion'] for o in inex)} de {len(inex)}")
    for f, etiqueta in (("primero", "1º mensaje"), ("guion", "guion entero")):
        cuenta = dict.fromkeys(TRAMOS, 0)
        for r in rs:
            for p in r["pedidos"]:
                cuenta[tramo(len(p[f]["encajan"] or []))] += 1
        sin = sum(p[f]["encajan"] is None for r in rs for p in r["pedidos"])
        print(f"  pedidos por cantidad ({etiqueta}): "
              + ", ".join(f"{t}: {n}" for t, n in cuenta.items())
              + (f", sin respuesta: {sin}" if sin else ""))
    destinos = dict.fromkeys(("solo", "lista", "5+", "perdido"), 0)
    for o in en_top:
        destinos[o["guion"]] += 1
    print("  objetivo con el guion entero: "
          + ", ".join(f"{d}: {n}" for d, n in destinos.items())
          + f"  → solo o lista: {destinos['solo'] + destinos['lista']} de {len(en_top)}")
    llamadas = [x for r in rs for x in r["llamadas"]]
    nuevas = [x["latencia_s"] for x in llamadas if not x["cache"] and x["latencia_s"]]
    print(f"  llamadas a filtrar: {len(llamadas)} ({len(llamadas) - len(nuevas)} del caché)"
          + (f"; latencia media {statistics.mean(nuevas):.2f} s, máx {max(nuevas):.2f} s"
             if nuevas else ""))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.filtrar")
    ap.add_argument("--solo", help="ids de casos separados por coma")
    ap.add_argument("--todos", action="store_true", help="los 32 casos, no sólo la mitad")
    a = ap.parse_args(argv)
    solo = set(a.solo.split(",")) if a.solo else None
    casos, faltan = seleccionar(cargar_casos(), solo, a.todos)
    if faltan:
        print(f"error: no existen los casos {', '.join(faltan)}")
        return 1
    try:
        with conexion() as cx:
            rs = []
            for caso in casos:
                rs.append(correr_caso(caso, cx))
                imprimir_caso(rs[-1])
                sys.stdout.flush()
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1
    resumen(rs)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
