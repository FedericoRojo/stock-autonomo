"""consultas.py — mensajes de cliente contra la búsqueda, por variante.

    python -m scripts.consultas                          la línea base (etapa 0)
    python -m scripts.consultas --variante hibrido       una variante de la etapa 1
    python -m scripts.consultas --variante hibrido --detalle   además, el top-5

Los mensajes son los de `imagenes/consultas_cliente.json`: lo que escribiría un
cliente por WhatsApp, cada uno con los productos que serían una respuesta
correcta.

Variantes
---------
    base          el mensaje entero, tal cual, por `buscar()` (la de facturas).
                  Es la línea base de la etapa 0: da lo mismo que entonces
                  mientras no cambie el catálogo.
    interpretado  `interpretar()` separa los pedidos y les saca el relleno;
                  cada pedido por la lista léxica de `buscar_pedido()`.
    vectorial     ídem, sólo la lista de embeddings.
    hibrido       ídem, las dos fusionadas por RRF.
La ablación de alias no es una variante: se siembra con
`scripts.catalogo --sin-alias`, se corre `scripts.embeddings` y se vuelve a
medir. La caché de embeddings la hace barata.

El archivo
----------
    {"id", "mensaje", "pedidos": [[nombres aceptables], ...], "rubro",
     "dificultad", "agotado"?, "nota"}

Un pedido por lista; cada lista tiene los nombres que cuentan como acierto
(varios cuando el mensaje es ambiguo). Un pedido `[]` es un producto que no
está en el catálogo. Los productos van por `nombre` y no por id, porque los ids
cambian con cada `reset`. Si un nombre no está en el catálogo, el script aborta:
un typo en el archivo daría un falso "no lo encontró".

Qué mide
--------
    por pedido      el mejor puesto de algún aceptable en el top-k (k=20), o
                    `–`. Con varios pedidos detectados, el mejor entre todas
                    sus listas: no se exige que el LLM los devuelva en orden.
    r@1, r@5, r@20  % de pedidos con algún aceptable en ese top, sobre los
                    pedidos de productos que existen.
    vacíos          % de mensajes sin ningún candidato.
    inexistentes    candidatos que se muestran igual cuando el producto no está.
    pedidos         (con LLM) mensajes en los que el número de pedidos
                    detectados coincide con el esperado, y latencia media.
    coseno          (con embeddings) el coseno del aceptable encontrado contra
                    el máximo de los inexistentes, y su AUC: si 1, hay un umbral
                    que separa "lo tenemos" de "no lo tenemos".

`agotado` no entra en la medición: la búsqueda no mira el stock.

Sólo lectura, como `scripts.evaluar`. Las variantes con LLM o embeddings hacen
llamadas la primera vez y después salen de la caché.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from app.catalogo.buscar import buscar
from app.base.db import SinBaseDeDatos, conexion
from scripts.catalogo import DIR_IMAGENES
from scripts.evaluar import auc

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUTA_CONSULTAS = DIR_IMAGENES / "consultas_cliente.json"
K = 20
CORTES = (1, 5, 20)
VARIANTES = ("base", "interpretado", "vectorial", "hibrido")
_MODO = {"interpretado": "lexica", "vectorial": "vectorial", "hibrido": "hibrido"}


def cargar(ruta=RUTA_CONSULTAS) -> list[dict]:
    return json.loads(ruta.read_text(encoding="utf-8"))


def faltantes(consultas: list[dict], nombres: set[str]) -> list[tuple[str, str]]:
    """(id, nombre) de cada aceptable que no está en el catálogo."""
    return [(c["id"], n) for c in consultas for p in c["pedidos"] for n in p
            if n not in nombres]


def puesto(candidatos: list[dict], aceptables: list[str]) -> int | None:
    """El mejor rank de un aceptable entre los candidatos; None si no está."""
    return next((c["rank"] for c in candidatos if c["nombre"] in aceptables), None)


# ---------------------------------------------------------------------------
# correr una variante
# ---------------------------------------------------------------------------

def correr(c: dict, variante: str, cx) -> dict:
    """Un mensaje → `{consulta, listas, puestos, cos, detectados, latencia, avisos}`.

    `listas` es una lista de candidatos por pedido detectado (una sola en
    `base`). `puestos` y `cos` van por pedido ESPERADO.
    """
    detectados = latencia = None
    avisos = []
    if variante == "base":
        listas = [buscar(c["mensaje"], k=K, cx=cx)["candidatos"]]
    else:
        from app.conversacion.buscar_cliente import buscar_pedido
        from app.conversacion.interpretar import interpretar

        r = interpretar(c["mensaje"])
        latencia, avisos = r["latencia_s"], r["avisos"]
        pedidos = r["pedidos"]
        if pedidos is None:
            avisos.append("sin interpretación: se busca el mensaje entero")
            pedidos = [{"texto": c["mensaje"]}]
        detectados = len(pedidos)
        listas = [buscar_pedido(p, k=K, modo=_MODO[variante], cx=cx) for p in pedidos]

    puestos, cos = [], []
    for aceptables in c["pedidos"]:
        mejores = [(p, lista) for lista in listas
                   if (p := puesto(lista, aceptables)) is not None]
        if mejores:
            p, lista = min(mejores, key=lambda x: x[0])
            puestos.append(p)
            cos.append(lista[p - 1].get("cos"))
        else:
            puestos.append(None)
            # Para un inexistente, el coseno más alto que se mostró: es lo que
            # un umbral tendría que dejar afuera.
            cos.append(max((x["cos"] for lista in listas for x in lista
                            if x.get("cos") is not None), default=None)
                       if not aceptables else None)
    return {"consulta": c, "listas": listas, "puestos": puestos, "cos": cos,
            "detectados": detectados, "latencia": latencia, "avisos": avisos}


# ---------------------------------------------------------------------------
# medir e imprimir
# ---------------------------------------------------------------------------

def _n_cands(r: dict) -> int:
    return len({x["producto_id"] for lista in r["listas"] for x in lista})


def medir(resultados: list[dict]) -> dict:
    """Agregados sobre una lista de resultados de `correr()`."""
    existentes = [p for r in resultados
                  for p, ped in zip(r["puestos"], r["consulta"]["pedidos"]) if ped]
    inexistentes = [_n_cands(r) for r in resultados
                    for ped in r["consulta"]["pedidos"] if not ped]
    m = {"mensajes": len(resultados), "pedidos": len(existentes)}
    for k in CORTES:
        m[f"r@{k}"] = (sum(p is not None and p <= k for p in existentes) / len(existentes)
                       if existentes else None)
    m["vacios"] = sum(not _n_cands(r) for r in resultados) / len(resultados)
    m["inexistentes"] = statistics.mean(inexistentes) if inexistentes else None
    return m


def _pct(x: float | None) -> str:
    return "   -  " if x is None else f"{x:6.1%}"


def _num(x: float | None) -> str:
    return "  -  " if x is None else f"{x:5.1f}"


def imprimir_por_mensaje(resultados: list[dict]) -> None:
    print(f"{'id':<4} {'dificultad':<24} {'rubro':<12} {'ped':>5} {'cands':>5}  "
          f"puestos   mensaje")
    for r in resultados:
        c = r["consulta"]
        puestos = " ".join("n/a" if not ped else ("–" if p is None else str(p))
                           for p, ped in zip(r["puestos"], c["pedidos"]))
        ped = "" if r["detectados"] is None else f"{r['detectados']}/{len(c['pedidos'])}"
        print(f"{c['id']:<4} {c['dificultad']:<24} {c['rubro']:<12} {ped:>5} "
              f"{_n_cands(r):>5}  {puestos:<8}  {c['mensaje']}")


def imprimir_agregado(titulo: str, resultados: list[dict], clave: str) -> None:
    grupos = defaultdict(list)
    for r in resultados:
        grupos[r["consulta"][clave]].append(r)
    cortes = "  ".join(f"{'r@' + str(k):>6}" for k in CORTES)
    print(f"\n{titulo:<24} {'msj':>3} {'ped':>3}  {cortes}  {'vacíos':>6}  {'inexist.':>8}")
    for nombre, rs in [*sorted(grupos.items()), ("total", resultados)]:
        m = medir(rs)
        celdas = "  ".join(_pct(m[f"r@{k}"]) for k in CORTES)
        print(f"{nombre:<24} {m['mensajes']:>3} {m['pedidos']:>3}  {celdas}  "
              f"{_pct(m['vacios'])}  {_num(m['inexistentes']):>8}")


def imprimir_llm(resultados: list[dict]) -> None:
    ok = sum(r["detectados"] == len(r["consulta"]["pedidos"]) for r in resultados)
    lat = [r["latencia"] for r in resultados if r["latencia"] is not None]
    print(f"\npedidos detectados = esperados: {ok} de {len(resultados)} mensajes"
          + (f"   latencia del LLM: media {statistics.mean(lat):.1f} s, "
             f"máx {max(lat):.1f} s" if lat else ""))
    for r in resultados:
        for a in r["avisos"]:
            print(f"  aviso {r['consulta']['id']}: {a}")


def imprimir_coseno(resultados: list[dict]) -> None:
    pos = [cs for r in resultados for cs, ped, p in
           zip(r["cos"], r["consulta"]["pedidos"], r["puestos"])
           if ped and p is not None and cs is not None]
    neg = [cs for r in resultados for cs, ped in zip(r["cos"], r["consulta"]["pedidos"])
           if not ped and cs is not None]
    if not pos or not neg:
        return
    a = auc(pos, neg)
    print(f"\ncoseno del aceptable encontrado: mediana {statistics.median(pos):.3f}, "
          f"mín {min(pos):.3f} (n={len(pos)})")
    print(f"coseno máximo en inexistentes:   {', '.join(f'{x:.3f}' for x in neg)}"
          f"   AUC {'-' if a is None else f'{a:.3f}'}")


def imprimir_detalle(resultados: list[dict]) -> None:
    for r in resultados:
        c = r["consulta"]
        print(f"\n{c['id']}  {c['mensaje']}")
        aceptables = {n for p in c["pedidos"] for n in p}
        for i, lista in enumerate(r["listas"]):
            if len(r["listas"]) > 1:
                print(f"  pedido {i + 1}")
            if not lista:
                print("    (sin candidatos)")
            for x in lista[:5]:
                marca = "*" if x["nombre"] in aceptables else " "
                cos = "" if x.get("cos") is None else f"cos {x['cos']:.3f}  "
                via = ",".join(x.get("via", []))
                print(f"  {marca}{x['rank']:>2}  {cos}{via:<8} {x['nombre']}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.consultas")
    ap.add_argument("--variante", choices=VARIANTES, default="base")
    ap.add_argument("--detalle", action="store_true",
                    help="el top-5 de cada pedido; * marca un aceptable")
    ap.add_argument("--archivo", default=str(RUTA_CONSULTAS),
                    help="otro archivo de consultas con el mismo formato "
                         "(p. ej. imagenes/consultas_validacion.json)")
    a = ap.parse_args(argv)

    try:
        consultas = cargar(Path(a.archivo))
    except FileNotFoundError as e:
        print(f"faltan las consultas: {e.filename}")
        return 1

    try:
        with conexion() as cx:
            cx.read_only = True
            nombres = {f["nombre"] for f in cx.execute("SELECT nombre FROM producto")}
            if not nombres:
                print("catálogo vacío: `python -m scripts.catalogo`")
                return 1
            malos = faltantes(consultas, nombres)
            if malos:
                print("estos nombres no están en el catálogo (¿typo en el archivo?):")
                for cid, n in malos:
                    print(f"  {cid}: {n}")
                return 1
            resultados = [correr(c, a.variante, cx) for c in consultas]
            cx.rollback()
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1

    print(f"variante={a.variante}   catálogo={len(nombres)} productos   "
          f"mensajes={len(consultas)}   k={K}\n")
    imprimir_por_mensaje(resultados)
    imprimir_agregado("por dificultad", resultados, "dificultad")
    imprimir_agregado("por rubro", resultados, "rubro")
    if a.variante != "base":
        imprimir_llm(resultados)
    if a.variante in ("vectorial", "hibrido"):
        imprimir_coseno(resultados)
    if a.detalle:
        imprimir_detalle(resultados)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
