"""facetas.py — ¿las facetas calculadas separan lo que las columnas no separan?

    python -m scripts.facetas --familias     familias de hermanos (seed + nuevas)
    python -m scripts.facetas --consultas    consultas genéricas, con su top-10
    python -m scripts.facetas --familias --detalle

Es la medición de la etapa 2 (reformulada) del plan de búsqueda conversacional.
Compara dos variantes sobre los mismos productos:

    columnas   `de_columnas()`: tipo / marca / color / contenido, sin LLM. Es lo
               que la base ya permitía.
    llm        `facetas()`: el LLM mira los nombres y dice en qué difieren.

Familias (`--familias`)
-----------------------
Grupos de productos parecidos, armados ANTES de ver una faceta:
  seed     las familias de hermanos de `anotacion_productos.json` (`grupos()` de
           `scripts/evaluar.py`), las de la etapa 0. El valor esperado de cada
           miembro es el de su atributo `eje()` en la anotación, o el de otro
           atributo que también distinga a la familia (`aceptados_seed`).
  nuevas   `imagenes/familias_nuevas.json`, con los productos cargados con la
           app, revisado a mano. Cada familia trae sus ejes y los valores
           aceptados de cada miembro.

Por familia se mide:
  separada   ninguna pareja de miembros queda sin separar (`sin_separar`). Más
             estricto que la etapa 0, que contaba un valor contra un vacío
             como distinto: acá eso no separa, porque preguntando por esa
             faceta el del vacío sigue en carrera.
  valores    por cada eje, la faceta que más coincide con lo esperado, y
             cuántos miembros tienen el valor aceptado. Se compara con
             `normalizar()`, sin contar espacios, y aceptando que las palabras
             de uno estén todas en el otro (`_coincide`); nada de parecidos:
             lo que no coincide se imprime con `--detalle` para revisarlo a ojo.
             Las reglas se agregaron el 02/10/2026, después de la primera
             corrida, cuyos errores eran de formato de la anotación.

Consultas (`--consultas`)
-------------------------
`imagenes/consultas_facetas.json`: `buscar_pedido` (híbrido, top-10) sobre cada
texto, y para cada variante la faceta que más separa, cuántos candidatos deja en
promedio (`separacion`) y qué % de candidatos no tiene valor en ella.

Lee la base y no escribe nada. Las llamadas al LLM quedan en el caché de
`data/facetas/crudo/`: correrlo de nuevo no las repite.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys

from app.base.db import SinBaseDeDatos, conexion
from app.conversacion.facetas import de_columnas, facetas, separacion, sin_separar
from app.catalogo.normalizar import normalizar
from scripts.catalogo import DIR_IMAGENES
from scripts.evaluar import cargar_anotacion, eje, grupos

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUTA_FAMILIAS = DIR_IMAGENES / "familias_nuevas.json"
RUTA_CONSULTAS = DIR_IMAGENES / "consultas_facetas.json"
K = 10

_SQL = ("SELECT id AS producto_id, nombre, tipo, marca, color, contenido_valor, "
        "contenido_unidad FROM producto WHERE {} = ANY(%s)")


def _productos(cx, columna: str, claves: list) -> list[dict]:
    """Las filas de `producto`, en el orden de `claves` (por `id` o `nombre`)."""
    filas = cx.execute(_SQL.format(columna), (claves,)).fetchall()
    campo = "producto_id" if columna == "id" else "nombre"
    por = {f[campo]: dict(f) for f in filas}
    faltan = [c for c in claves if c not in por]
    if faltan:
        raise LookupError(f"no están en la base: {faltan}")
    return [por[c] for c in claves]


# ---------------------------------------------------------------------------
# familias
# ---------------------------------------------------------------------------

def familias_seed(cx) -> list[dict]:
    """Las familias de hermanos de la anotación, en el formato de las nuevas."""
    anotacion = cargar_anotacion()
    por_nombre = {a["nombre"]: a for a in anotacion}
    herm, _ = grupos(anotacion)
    vistas = sorted({frozenset({n, *hs}) for n, hs in herm.items()},
                    key=lambda fam: (por_nombre[min(fam)]["tipo"], min(fam)))
    salida = []
    for fam in vistas:
        nombres = sorted(fam)
        a = por_nombre[nombres[0]]
        e = eje(a, *[por_nombre[n] for n in nombres[1:]])
        prods = _productos(cx, "nombre", nombres)
        anots = [por_nombre[p["nombre"]] for p in prods]
        salida.append({
            "familia": " ".join(filter(None, [a["tipo"], a["marca"], a["linea"]])),
            "ejes": [e],
            "miembros": [{"id": p["producto_id"], "nombre": p["nombre"],
                          "valores": {e: aceptados_seed(an, e, anots)}}
                         for p, an in zip(prods, anots)]})
    return salida


def aceptados_seed(a: dict, e: str, familia: list[dict]) -> list:
    """Lo que vale como respuesta de `a` en el eje `e`: su valor en `e`, y
    además el de cualquier otro atributo que todos los de la familia anotaron
    y que no vale lo mismo en todos. `eje()` elige uno solo por prioridad
    (modelo antes que capacidad), pero la perforadora se separa igual de bien
    por las hojas que por el modelo."""
    comunes = set.intersection(*(set(f["atributos"]) for f in familia))
    otros = sorted(c for c in comunes - {e}
                   if len({f["atributos"][c] for f in familia}) > 1)
    return [a["atributos"].get(e), *(a["atributos"][c] for c in otros)]


def _coincide(valor, aceptados: list) -> bool:
    """Igual sin contar espacios (`cr 1220` = `CR1220`), o las palabras de uno
    están todas en el otro (`18 mm` en `18 mm x 50 m`, `tomate` en `tomate
    loco raton`). Por palabras enteras: `2 hojas` no está en `12 hojas`."""
    if valor is None:
        return None in aceptados
    v = normalizar(valor)
    for a in aceptados:
        if a is None or not normalizar(a).split() or not v.split():
            continue
        n = normalizar(a)
        if v.replace(" ", "") == n.replace(" ", ""):
            return True
        pv, pa = set(v.split()), set(n.split())
        if pv <= pa or pa <= pv:
            return True
    return False


def puntuar(fam: dict, facs: list[dict]) -> dict:
    """Una familia y sus facetas → `{separada, pares, aciertos, total, por_eje}`."""
    ids = [m["id"] for m in fam["miembros"]]
    pares = sin_separar(facs, ids)
    aciertos = total = 0
    por_eje = {}
    for e in fam["ejes"]:
        def hits(f):
            return [m for m in fam["miembros"]
                    if _coincide(f["valores"].get(m["id"]) if f else None, m["valores"][e])]
        mejor = max(facs, key=lambda f: len(hits(f)), default=None)
        ok = hits(mejor)
        aciertos += len(ok)
        total += len(fam["miembros"])
        por_eje[e] = {"faceta": mejor["nombre"] if mejor else None,
                      "errores": [(m["id"], (mejor["valores"].get(m["id"]) if mejor else None),
                                   m["valores"][e])
                                  for m in fam["miembros"] if m not in ok]}
    return {"separada": not pares, "pares": pares, "aciertos": aciertos,
            "total": total, "por_eje": por_eje}


def correr_familias(detalle: bool) -> int:
    with conexion() as cx:
        cx.read_only = True
        grupos_ = [("seed", familias_seed(cx))]
        nuevas = json.loads(RUTA_FAMILIAS.read_text(encoding="utf-8"))
        prods = {}
        for fam in [*grupos_[0][1], *nuevas]:
            ids = [m["id"] for m in fam["miembros"]]
            prods[fam["familia"]] = _productos(cx, "id", ids)
        cx.rollback()
    grupos_.append(("nuevas", nuevas))

    latencias = []
    for origen, fams in grupos_:
        print(f"\n== familias {origen} ({len(fams)}) ==")
        print(f"{'familia':<36} {'n':>2}  {'columnas':<16} {'llm':<16} ejes")
        tot = {"columnas": [0, 0, 0], "llm": [0, 0, 0]}   # separadas, aciertos, total
        for fam in fams:
            ps = prods[fam["familia"]]
            r_llm = facetas(ps)
            if r_llm["latencia_s"] and not r_llm["cache"]:
                latencias.append(r_llm["latencia_s"])
            res = {"columnas": puntuar(fam, de_columnas(ps)),
                   "llm": puntuar(fam, r_llm["facetas"] or [])}
            celdas = []
            for v, r in res.items():
                t = tot[v]
                t[0] += r["separada"]
                t[1] += r["aciertos"]
                t[2] += r["total"]
                celdas.append(f"{'sí' if r['separada'] else 'no':<3}{r['aciertos']:>3}/{r['total']:<3}")
            ejes = ", ".join(f"{e}→{res['llm']['por_eje'][e]['faceta']}" for e in fam["ejes"])
            print(f"{fam['familia'][:36]:<36} {len(ps):>2}  {celdas[0]:<16} {celdas[1]:<16} {ejes}")
            if detalle:
                _detalle_familia(ps, r_llm, res["llm"])
        for v, (s, a, t) in tot.items():
            print(f"  {v:<9} {s} de {len(fams)} familias separadas; "
                  f"valores {a}/{t} ({a / t:.0%})" if t else "")
    if latencias:
        print(f"\nlatencia LLM (llamadas nuevas): media {statistics.mean(latencias):.1f} s, "
              f"máx {max(latencias):.1f} s")
    return 0


def _detalle_familia(ps: list[dict], r: dict, punt: dict) -> None:
    for f in r["facetas"] or []:
        print(f"    {f['nombre']}: " + "; ".join(
            f"{p['producto_id']}={f['valores'].get(p['producto_id'])}" for p in ps))
    for e, d in punt["por_eje"].items():
        for pid, dado, esperado in d["errores"]:
            print(f"    ✗ {e} {pid}: dio {dado!r}, se esperaba {esperado}")
    if punt["pares"]:
        print(f"    sin separar: {punt['pares']}")
    for a in r["avisos"]:
        print(f"    aviso: {a}")


# ---------------------------------------------------------------------------
# consultas
# ---------------------------------------------------------------------------

def _mejor(facs: list[dict]) -> tuple[str | None, float, float]:
    """(faceta, candidatos que deja en promedio, % sin valor) de la que más separa."""
    if not facs:
        return None, float("nan"), float("nan")
    f = min(facs, key=lambda f: separacion(f["valores"]))
    vals = list(f["valores"].values())
    return f["nombre"], separacion(f["valores"]), vals.count(None) / len(vals)


def correr_consultas(detalle: bool) -> int:
    from app.conversacion.buscar_cliente import buscar_pedido

    consultas = json.loads(RUTA_CONSULTAS.read_text(encoding="utf-8"))
    print(f"{'consulta':<18} {'n':>2}  {'columnas: faceta, quedan, sin valor':<38} "
          f"{'llm: faceta, quedan, sin valor':<38} lat")
    latencias = []
    cumplen = 0
    for c in consultas:
        with conexion() as cx:
            cx.read_only = True
            cands = buscar_pedido({"texto": c["texto"]}, k=K, cx=cx)
            ps = _productos(cx, "id", [x["producto_id"] for x in cands])
            cx.rollback()
        r = facetas(ps)
        if r["latencia_s"] and not r["cache"]:
            latencias.append(r["latencia_s"])
        celdas = []
        for facs in (de_columnas(ps), r["facetas"] or []):
            nombre, quedan, sin = _mejor(facs)
            celdas.append(f"{nombre or '—'} · {quedan:.1f} · {sin:.0%}" if nombre else "—")
        _, quedan_llm, _ = _mejor(r["facetas"] or [])
        cumplen += quedan_llm <= len(ps) / 2
        print(f"{c['texto'][:18]:<18} {len(ps):>2}  {celdas[0]:<38} {celdas[1]:<38} "
              f"{r['latencia_s'] or 0:.0f}s{' (caché)' if r['cache'] else ''}")
        if detalle:
            _detalle_consulta(ps, r)
    print(f"\n{cumplen} de {len(consultas)} consultas: la mejor faceta del LLM deja "
          f"como mucho la mitad de los candidatos")
    if latencias:
        print(f"latencia LLM (llamadas nuevas): media {statistics.mean(latencias):.1f} s, "
              f"máx {max(latencias):.1f} s")
    return 0


def _detalle_consulta(ps: list[dict], r: dict) -> None:
    facs = r["facetas"] or []
    for p in ps:
        vals = " | ".join(f"{f['nombre']}={f['valores'].get(p['producto_id'])}" for f in facs)
        print(f"    {p['producto_id']:>4} {p['nombre'][:50]:<50} {vals}")
    for a in r["avisos"]:
        print(f"    aviso: {a}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.facetas")
    ap.add_argument("--familias", action="store_true")
    ap.add_argument("--consultas", action="store_true")
    ap.add_argument("--detalle", action="store_true",
                    help="las facetas de cada caso y los valores que no coinciden")
    a = ap.parse_args(argv)
    if not (a.familias or a.consultas):
        ap.error("pedí --familias, --consultas o las dos")
    try:
        if a.familias:
            correr_familias(a.detalle)
        if a.consultas:
            print()
            correr_consultas(a.detalle)
    except (SinBaseDeDatos, LookupError) as e:
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
