"""evaluar.py — comparar variantes de `buscar()` sobre el catálogo actual.

    python -m scripts.evaluar                          todas las variantes
    python -m scripts.evaluar --variante actual --por-perturbacion
    python -m scripts.evaluar --pesos 1,0.5,0.2 --umbral 0.35
    python -m scripts.evaluar --variante actual --detalle
    python -m scripts.evaluar --variante actual --fallas
    python -m scripts.evaluar --variante actual --familias [--fallas]
    python -m scripts.evaluar --json resultados.json

Es el instrumento para decidir cambios en la búsqueda; los tests son la red
que avisa si algo se rompió. La diferencia importa: la suite de positivos
sintéticos sólo mira si el correcto aparece, y una búsqueda que devuelve el
correcto más cuatro productos sin relación le parece perfecta. Acá se mide
también eso.

Qué mide
--------
    positivos   cada producto del catálogo, dañado con `PERTURBACIONES` (las
                mismas de la suite), buscado de vuelta.
                  r@1 ident  primero, sobre los casos identificables
                  ok@1 amb   en los ambiguos, el primero es alguno de los
                             compatibles
                  r@k        el correcto está en el top-k, sobre todos
    negativos   las mismas consultas sin el producto correcto en el catálogo:
                qué se le muestra a un producto nuevo.
                  mostrados  candidatos promedio
                  vacíos     % de consultas sin ningún candidato
    reales      los renglones confirmados de `data/facturas/*.json`, también
                sin su propio producto. Positivo no tiene sentido: esos
                productos se crearon desde esos mismos renglones.
    casi-duplicados   (`--familias`) consultas cuyo producto correcto NO está,
                pero sí uno muy parecido que no hay que confirmar: el "falso
                positivo difícil" (hn). Tres fuentes:
                  cambio              un nombre del catálogo con otro color u
                                      otro número (`CAMBIOS`); hn = el original
                  hermana ausente     un producto anotado, excluido; hn = sus
                                      hermanas (mismo tipo, marca y línea)
                  otra marca ausente  ídem; hn = mismo tipo, otra marca
                Por eje (qué los distingue):
                  hn@1       % en que el hn queda primero. Alto no es error:
                             es la sugerencia para "variante de".
                  score hn   mediana del score del hn (0 si no se propuso)
                  AUC        P(score del correcto en un positivo > score del
                             hn). 1 = hay un umbral que confirma los positivos
                             sin confirmar nunca un hn; 0.5 = indistinguibles.
                  Δ          (sólo `cambio`) score del original buscado por su
                             nombre menos buscado con el cambio. Se compara con
                             las filas de referencia: el mismo Δ para un daño
                             que NO cambia el producto (typo, truncado). Si
                             Δ_color ≈ Δ_typo, el score no distingue "otro
                             color" de "mal leído".
                Y la confusión: en los positivos de productos con hermanas,
                % en que el primero es una hermana.
                Hermanas y pares de otra marca se deducen de la anotación
                (`imagenes/anotacion_productos.json`); los productos sin anotar
                —los creados por confirmaciones— sólo entran en `cambio`.
    listas      (`--familias`) qué más aparece en el top-k además del correcto.
                Cada candidato, contra el producto del que salió la consulta:
                  relacionado  mismo tipo (otra cartulina: la variante que
                               sirve para decidir "es nuevo")
                  cercano      otro tipo del mismo rubro (`imagenes/rubros.json`:
                               cartulina ↔ papel madera)
                  basura       otro rubro (cartulina ↔ pila)
                  sin anotar   no se puede juzgar; se reporta para que se vea
                               cuánto quedó sin mirar
                Sobre tres juegos de consultas de productos anotados: los
                positivos, esos mismos sin el correcto en el catálogo (producto
                nuevo), y los cambios sintéticos.

Un caso es AMBIGUO cuando la consulta, normalizada y sin espacios, es prefijo
del nombre de dos o más productos: `PAPEL CREPE LUMA` sirve igual para los
cuatro colores. El daño se llevó lo que los distinguía y acertar el primero es
suerte, así que no se cuenta como recall@1. La regla es mecánica a propósito,
sin listas a mano.

Cómo, y por qué es de sólo lectura
----------------------------------
Una sola consulta SQL por búsqueda (`filas_crudas`, con el umbral más bajo de
las variantes pedidas); cada variante y cada negativo se resuelven después en
Python sobre esas filas: se filtra `trgm >= umbral or via_fts`, se saca el
producto excluido y se llama a `combinar()`. Es lo mismo que haría `buscar()`,
incluida la normalización de fts sin el excluido. La conexión se abre en modo
`read_only`: a diferencia de `scripts.banco`, esto no toca la base.

Los números valen para la base sobre la que se midieron: el catálogo crece con
cada confirmación, y por eso la cabecera dice cuántos productos había.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime

from app.catalogo.buscar import PESOS, UMBRAL_TRGM, combinar, filas_crudas
from app.base.db import SinBaseDeDatos, conexion
from app.base.entorno import DIR_FACTURAS
from app.catalogo.normalizar import normalizar, numeros
from scripts.catalogo import DIR_IMAGENES
from scripts.perturbaciones import CAMBIOS, COLORES, PERTURBACIONES

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# nombre → (pesos, umbral de trigramas). Una idea nueva es una entrada más.
VARIANTES: dict[str, tuple[dict[str, float], float]] = {
    "actual":      (PESOS, UMBRAL_TRGM),
    "umbral 0.30": (PESOS, 0.30),
    "umbral 0.35": (PESOS, 0.35),
    "umbral 0.45": (PESOS, 0.45),
    "umbral 0.50": (PESOS, 0.50),
    "sin fts":     ({**PESOS, "fts": 0.0}, UMBRAL_TRGM),
    "sin num":     ({**PESOS, "jaccard_num": 0.0}, UMBRAL_TRGM),
    "num 0.2":     ({**PESOS, "jaccard_num": 0.2}, UMBRAL_TRGM),
}


def _compacto(s: str) -> str:
    return normalizar(s).replace(" ", "")


def candidatos(filas: list[dict], nums, pesos: dict[str, float],
               umbral: float, k: int, excluir: int | None = None) -> list[dict]:
    """Lo que `buscar()` devolvería con este umbral, sin `excluir` en el catálogo.

    `filas` tienen que venir de `filas_crudas` con un umbral <= `umbral`.
    """
    fs = []
    for f in filas:
        if f["producto_id"] == excluir:
            continue
        via_trgm = float(f["trgm"]) >= umbral
        if via_trgm or f["via_fts"]:
            fs.append({**f, "via_trgm": via_trgm})
    return combinar(fs, nums, pesos)[:k]


# ---------------------------------------------------------------------------
# los casos
# ---------------------------------------------------------------------------

def _positivos(catalogo: list[dict]) -> list[dict]:
    """(perturbación, producto) → consulta, con el mismo criterio de la suite:
    si el daño no cambió nada o dejó la consulta vacía, el caso no cuenta."""
    compactos = [(p["id"], p["nombre_norm"].replace(" ", "")) for p in catalogo]
    casos = []
    for pert, danar in PERTURBACIONES.items():
        for p in catalogo:
            q = danar(p["nombre"])
            if pert != "identidad" and (q == p["nombre"] or not q.strip()):
                continue
            if not normalizar(q):
                continue
            qc = _compacto(q)
            compatibles = {pid for pid, nc in compactos if nc.startswith(qc)}
            casos.append({
                "pert": pert, "pid": p["id"], "consulta": q,
                "compatibles": compatibles,
                "ambiguo": p["id"] in compatibles and len(compatibles) >= 2,
            })
    return casos


def _reales(cx) -> tuple[list[dict], list[str]]:
    """Los renglones confirmados de las facturas guardadas, con su producto."""
    casos, ids = [], []
    for ruta in sorted(DIR_FACTURAS.glob("*.json")):
        doc = json.loads(ruta.read_text(encoding="utf-8"))
        verdad = {r["fila"]: r["producto_id"] for r in cx.execute(
            "SELECT fila, producto_id FROM renglon_factura "
            "WHERE id_subida = %s AND producto_id IS NOT NULL", (doc["id"],))}
        if not verdad:
            continue
        ids.append(doc["id"])
        for fila, item in enumerate(doc["doc"]["items"]):
            q = item.get("descripcion") or ""
            if fila in verdad and normalizar(q):
                casos.append({"factura": doc["id"], "fila": fila,
                              "pid": verdad[fila], "consulta": q})
    return casos, ids


# ---------------------------------------------------------------------------
# medir
# ---------------------------------------------------------------------------

def _pct(x: float | None) -> str:
    return "   -  " if x is None else f"{x:6.1%}"


def _prop(aciertos: int, n: int) -> float | None:
    return aciertos / n if n else None


def medir_positivos(casos: list[dict], pesos, umbral, k) -> dict:
    ident = [c for c in casos if not c["ambiguo"]]
    amb = [c for c in casos if c["ambiguo"]]
    top = [candidatos(c["filas"], c["nums"], pesos, umbral, k) for c in casos]
    ids = {id(c): [x["producto_id"] for x in t] for c, t in zip(casos, top)}
    neg = [candidatos(c["filas"], c["nums"], pesos, umbral, k, excluir=c["pid"])
           for c in casos]
    return {
        "n": len(casos), "ident": len(ident), "amb": len(amb),
        "r1_ident": _prop(sum(ids[id(c)][:1] == [c["pid"]] for c in ident), len(ident)),
        "ok1_amb": _prop(sum(bool(ids[id(c)]) and ids[id(c)][0] in c["compatibles"]
                             for c in amb), len(amb)),
        "rk": _prop(sum(c["pid"] in ids[id(c)] for c in casos), len(casos)),
        "neg_mostrados": statistics.mean(len(t) for t in neg) if neg else None,
        "neg_vacios": _prop(sum(not t for t in neg), len(neg)),
    }


def medir_reales(casos: list[dict], pesos, umbral, k) -> dict:
    neg = [candidatos(c["filas"], c["nums"], pesos, umbral, k, excluir=c["pid"])
           for c in casos]
    return {"n": len(casos),
            "mostrados": statistics.mean(len(t) for t in neg) if neg else None,
            "vacios": _prop(sum(not t for t in neg), len(neg))}


# ---------------------------------------------------------------------------
# casi-duplicados
# ---------------------------------------------------------------------------

RUTA_ANOTACION = DIR_IMAGENES / "anotacion_productos.json"
RUTA_RUBROS = DIR_IMAGENES / "rubros.json"

# Qué atributo le da nombre al eje cuando difieren varios: las perforadoras
# Kangaro difieren en modelo y capacidad, y el que manda es el modelo.
_PRIORIDAD_EJE = ["color", "modelo", "contenido", "medida", "capacidad", "figura"]

# Daños que NO cambian el producto: la vara contra la que se lee el Δ.
_REFERENCIA = ["typo", "minusculas", "truncar_70", "combinada"]


def cargar_anotacion(ruta=RUTA_ANOTACION) -> list[dict]:
    return json.loads(ruta.read_text(encoding="utf-8"))


def cargar_rubros(ruta=RUTA_RUBROS) -> dict[str, str]:
    """tipo → rubro. El archivo va al revés (rubro → tipos) porque así se lee."""
    return {t: r for r, tipos in json.loads(ruta.read_text(encoding="utf-8")).items()
            for t in tipos}


def clase(q: dict | None, c: dict | None, rubros: dict[str, str]) -> str:
    """Qué es el candidato `c` para una consulta que salió del producto `q`
    (las dos, entradas de la anotación; `None` si no están anotadas)."""
    if q is None or c is None:
        return "sin anotar"
    if q["tipo"] == c["tipo"]:
        return "relacionado"
    if rubros.get(q["tipo"]) == rubros.get(c["tipo"]):
        return "cercano"
    return "basura"


def eje(a: dict, *otros: dict) -> str:
    """El atributo que distingue a `a` de `otros`, según `_PRIORIDAD_EJE`.

    Cuentan primero los atributos que los dos tienen y difieren; uno que sólo
    uno de los dos anotó no es el eje. Sin eso, el único squishy con medida
    arrastraba a los cinco al eje `medida` cuando difieren en la figura.
    """
    def distintos(ambos: bool) -> set[str]:
        return {c for b in otros
                for c in set(a["atributos"]) | set(b["atributos"])
                if a["atributos"].get(c) != b["atributos"].get(c)
                and (not ambos or (c in a["atributos"] and c in b["atributos"]))}
    difieren = distintos(ambos=True) or distintos(ambos=False)
    for c in _PRIORIDAD_EJE:
        if c in difieren:
            return c
    return min(difieren, default="ninguno")


def grupos(anotacion: list[dict]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Por nombre: sus hermanas y sus pares de otra marca.

    Hermanas: mismo tipo, marca y línea. "Sin marca" cuenta como una marca
    más —los squishy son hermanos entre sí—, decidido en la revisión de la
    anotación. Otra marca: mismo tipo y marca distinta. Mismo tipo y marca
    con otra línea (Giotto Maxi / Maxi Neón) no es ninguna de las dos. Los
    `dudoso` no entran.
    """
    validas = [a for a in anotacion if not a["dudoso"]]
    hermanas, otra = defaultdict(set), defaultdict(set)
    for a in validas:
        for b in validas:
            if a is b or a["tipo"] != b["tipo"]:
                continue
            if (a["marca"], a["linea"]) == (b["marca"], b["linea"]):
                hermanas[a["nombre"]].add(b["nombre"])
            elif a["marca"] != b["marca"]:
                otra[a["nombre"]].add(b["nombre"])
    return dict(hermanas), dict(otra)


def auc(pos: list[float], neg: list[float]) -> float | None:
    """P(un positivo al azar puntúa más que un negativo al azar); empate = 1/2.

    Es la U de Mann-Whitney normalizada. El doble bucle alcanza: son miles
    de positivos contra cientos de negativos.
    """
    if not pos or not neg:
        return None
    gana = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return gana / (len(pos) * len(neg))


def _sin_colision(cambiar, nombre: str, compactos) -> str | None:
    """`cambiar(nombre, salto)` con el primer salto que no cae sobre un producto
    del catálogo (mismo criterio de prefijo que la regla de ambigüedad).
    `None` si el nombre no tiene qué cambiar o todos los saltos colisionan."""
    for salto in range(1, len(COLORES)):
        q = cambiar(nombre, salto)
        if q == nombre:
            return None
        qc = _compacto(q)
        if qc and not any(nc.startswith(qc) for _, nc in compactos):
            return q
    return None


def _casi_duplicados(catalogo: list[dict], anotacion: list[dict]) -> tuple[list[dict], dict]:
    """Los casos de `--familias` y, por producto anotado, sus hermanas y su eje
    (que `medir_casi` necesita para la confusión en los positivos)."""
    compactos = [(p["id"], p["nombre_norm"].replace(" ", "")) for p in catalogo]
    pid = {p["nombre"]: p["id"] for p in catalogo}
    anot = {a["nombre"]: a for a in anotacion}
    casos = []
    for eje_, cambiar in CAMBIOS.items():
        for p in catalogo:
            q = _sin_colision(cambiar, p["nombre"], compactos)
            if q:
                casos.append({"caso": "cambio", "eje": eje_, "consulta": q,
                              "excluir": None, "hn": {p["id"]}, "origen": p["id"]})

    hermanas, otra = grupos(anotacion)
    ctx = {"hermanas": {}, "eje": {},
           "anot": {pid[n]: a for n, a in anot.items() if n in pid}}
    for caso, pares in (("hermana ausente", hermanas), ("otra marca ausente", otra)):
        for nombre, otros in sorted(pares.items()):
            hn = {pid[o] for o in otros if o in pid}
            if nombre not in pid or not hn:
                continue
            e = "marca" if caso == "otra marca ausente" else \
                eje(anot[nombre], *(anot[o] for o in otros))
            casos.append({"caso": caso, "eje": e, "consulta": nombre,
                          "excluir": pid[nombre], "hn": hn, "origen": pid[nombre]})
            if caso == "hermana ausente":
                ctx["hermanas"][pid[nombre]] = hn
                ctx["eje"][pid[nombre]] = e
    return casos, ctx


def _score_de(cands: list[dict], pids: set[int]) -> float:
    """El mejor score entre `pids`; 0 si ninguno fue propuesto."""
    return max((c["score"] for c in cands if c["producto_id"] in pids), default=0.0)


def _med(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def medir_casi(casos: list[dict], positivos: list[dict], ctx: dict,
               pesos, umbral) -> dict:
    """Las filas por (caso, eje), las de referencia y la confusión.

    Los scores se toman sobre la lista entera, no sobre el top-k: un hn que
    quedó sexto igual tiene un score, y es el que decide un umbral.
    """
    s_pos, top1_pos = {}, {}
    for c in positivos:
        cands = candidatos(c["filas"], c["nums"], pesos, umbral, None)
        s_pos[(c["pert"], c["pid"])] = _score_de(cands, {c["pid"]})
        top1_pos[id(c)] = cands[0]["producto_id"] if cands else None
    pos = list(s_pos.values())
    ident = {pid: s for (pert, pid), s in s_pos.items() if pert == "identidad"}

    por_grupo = defaultdict(list)
    for c in casos:
        cands = candidatos(c["filas"], c["nums"], pesos, umbral, None,
                           excluir=c["excluir"])
        s = _score_de(cands, c["hn"])
        c["_score_hn"], c["_top"] = s, cands
        delta = ident[c["origen"]] - s \
            if c["caso"] == "cambio" and c["origen"] in ident else None
        por_grupo[(c["caso"], c["eje"])].append(
            (s, bool(cands) and cands[0]["producto_id"] in c["hn"], delta))

    filas = []
    for (caso, e), xs in por_grupo.items():
        scores = [s for s, _, _ in xs]
        deltas = [d for _, _, d in xs if d is not None]
        filas.append({"caso": caso, "eje": e, "n": len(xs),
                      "hn1": _prop(sum(t for _, t, _ in xs), len(xs)),
                      "score_hn": _med(scores), "auc": auc(pos, scores),
                      "delta": _med(deltas)})
    for pert in _REFERENCIA:
        ds = [ident[pid] - s for (p, pid), s in s_pos.items()
              if p == pert and pid in ident]
        filas.append({"caso": "referencia", "eje": pert, "n": len(ds),
                      "hn1": None, "score_hn": None, "auc": None,
                      "delta": _med(ds)})

    confusion = defaultdict(lambda: [0, 0])     # (eje, ambiguo) → [n, confundidos]
    for c in positivos:
        herm = ctx["hermanas"].get(c["pid"])
        if herm:
            k_ = (ctx["eje"][c["pid"]], c["ambiguo"])
            confusion[k_][0] += 1
            confusion[k_][1] += top1_pos[id(c)] in herm
    return {"positivos": {"n": len(pos), "score": _med(pos)},
            "filas": sorted(filas, key=lambda f: (f["caso"], f["eje"])),
            "confusion": [{"eje": e, "ambiguo": amb, "n": n,
                           "conf1": _prop(m, n)}
                          for (e, amb), (n, m) in sorted(confusion.items())]}


def _imprimir_casi(m: dict) -> None:
    f3 = lambda x: "    -" if x is None else f"{x:5.3f}"
    p = m["positivos"]
    print(f"  casi-duplicados · positivos: n={p['n']}, "
          f"score del correcto (mediana)={f3(p['score'])}")
    print(f"  {'caso':<19} {'eje':<11} {'n':>4} {'hn@1':>6} "
          f"{'score hn':>8} {'AUC':>5} {'Δ':>6}")
    for f in m["filas"]:
        print(f"  {f['caso']:<19} {f['eje']:<11} {f['n']:4d} {_pct(f['hn1'])} "
              f"{f3(f['score_hn']):>8} {f3(f['auc'])} {f3(f['delta']):>6}")
    print("\n  hermana presente: el primero es una hermana y no el correcto")
    print(f"  {'eje':<11} {'':<10} {'n':>4} {'conf@1':>6}")
    for f in m["confusion"]:
        print(f"  {f['eje']:<11} {'ambiguo' if f['ambiguo'] else 'ident':<10} "
              f"{f['n']:4d} {_pct(f['conf1'])}")


def _fallas_casi(casos, nombres, pos_mediana, k) -> None:
    print(f"\n  casi-duplicados con score hn >= la mediana de los positivos "
          f"({pos_mediana:.3f}):")
    malos = sorted((c for c in casos if c["_score_hn"] >= pos_mediana),
                   key=lambda c: -c["_score_hn"])
    for c in malos:
        hn = ", ".join(nombres[h] for h in sorted(c["hn"]))
        print(f"\n  [{c['caso']} · {c['eje']}] {c['consulta']!r}\n    hn: {hn}")
        _listar(c["_top"][:k])
    if not malos:
        print("  (ninguno)")


_CLASES = ["relacionado", "cercano", "basura", "sin anotar"]


def medir_listas(positivos: list[dict], casi: list[dict], ctx: dict,
                 rubros: dict[str, str], pesos, umbral, k) -> dict:
    """Qué acompaña al correcto en el top-k, por juego de consultas.

    Sólo cuentan consultas cuyo producto de origen está anotado: sin su tipo
    no hay contra qué juzgar. Los porcentajes de clase son sobre los
    candidatos que NO son el correcto.
    """
    anot = ctx["anot"]
    juegos = {
        "positivos": [(c, c["pid"], None) for c in positivos if c["pid"] in anot],
        "producto nuevo": [(c, c["pid"], c["pid"]) for c in positivos
                           if c["pid"] in anot],
        "cambio": [(c, c["origen"], None) for c in casi
                   if c["caso"] == "cambio" and c["origen"] in anot],
    }
    filas, basura = [], defaultdict(list)
    for juego, consultas in juegos.items():
        cuenta = dict.fromkeys(_CLASES, 0)
        con_basura = basura_1 = 0
        for c, origen, excluir in consultas:
            top = candidatos(c["filas"], c["nums"], pesos, umbral, k, excluir=excluir)
            # En los positivos el origen es el correcto: no se clasifica. En
            # `cambio` el origen es el original, y sí: es la variante.
            clases = [None if juego == "positivos" and cand["producto_id"] == origen
                      else clase(anot[origen], anot.get(cand["producto_id"]), rubros)
                      for cand in top]
            for cand, cl in zip(top, clases):
                if cl is None:
                    continue
                cuenta[cl] += 1
                if cl == "basura":
                    basura[(anot[origen]["tipo"], anot[cand["producto_id"]]["tipo"])
                           ].append((juego, c["consulta"], cand))
            con_basura += "basura" in clases
            basura_1 += clases[:1] == ["basura"]
        otros = sum(cuenta.values())
        filas.append({"juego": juego, "n": len(consultas),
                      "otros": otros / len(consultas) if consultas else None,
                      **{cl: _prop(cuenta[cl], otros) for cl in _CLASES},
                      "con_basura": _prop(con_basura, len(consultas)),
                      "basura_1": _prop(basura_1, len(consultas))})
    return {"filas": filas, "_basura": basura}


def _imprimir_listas(m: dict, k: int) -> None:
    print(f"\n  calidad de la lista (top-{k}): lo que aparece además del correcto")
    print(f"  {'consultas':<15} {'n':>5} {'otros':>5} | {'relac':>6} {'cercano':>7} "
          f"{'basura':>6} {'s/anot':>6} | {'con basura':>10} {'basura 1º':>9}")
    for f in m["filas"]:
        otros = "    -" if f["otros"] is None else f"{f['otros']:5.2f}"
        print(f"  {f['juego']:<15} {f['n']:5d} {otros} | {_pct(f['relacionado'])} "
              f"{_pct(f['cercano']):>7} {_pct(f['basura'])} {_pct(f['sin anotar'])} | "
              f"{_pct(f['con_basura']):>10} {_pct(f['basura_1']):>9}")


def _fallas_listas(m: dict) -> None:
    print("\n  basura en las listas, por (tipo buscado ← tipo que apareció):")
    if not m["_basura"]:
        print("  (ninguna)")
    for (tq, tc), casos in sorted(m["_basura"].items(), key=lambda x: -len(x[1])):
        juego, consulta, cand = max(casos, key=lambda x: x[2]["score"])
        print(f"\n  {tq} ← {tc}: {len(casos)} veces. Peor caso ({juego}):"
              f"\n    {consulta!r}\n    → #{cand['rank']} {cand['nombre']} "
              f"(score {cand['score']:.3f}, via {'+'.join(cand['via'])})")


def _fila_resumen(nombre: str, p: dict, r: dict) -> str:
    mostr = lambda x: "   -" if x is None else f"{x:4.2f}"
    return (f"{nombre:<13} | {p['n']:4d} {p['ident']:5d} {p['amb']:4d} "
            f"{_pct(p['r1_ident'])} {_pct(p['ok1_amb'])} {_pct(p['rk'])} | "
            f"{mostr(p['neg_mostrados']):>9} {_pct(p['neg_vacios'])} | "
            f"{r['n']:4d} {mostr(r['mostrados']):>9} {_pct(r['vacios'])}")


def _cabecera_resumen(k: int) -> str:
    return (f"{'variante':<13} | {'n':>4} {'ident':>5} {'amb':>4} "
            f"{'r@1 id':>6} {'ok@1 a':>6} {f'r@{k}':>6} | "
            f"{'mostrados':>9} {'vacíos':>6} | {'n':>4} {'mostrados':>9} {'vacíos':>6}\n"
            f"{'':<13} | {'positivos sintéticos':<37} | {'negativos':<16} | "
            f"{'facturas reales (negativos)'}")


# ---------------------------------------------------------------------------
# listados para mirar a ojo
# ---------------------------------------------------------------------------

def _fmt(x) -> str:
    return "  -  " if x is None else f"{x:5.3f}"


def _listar(cands: list[dict]) -> None:
    if not cands:
        print("      (sin candidatos)")
    for c in cands:
        print(f"      {c['rank']:>2} {_fmt(c['score'])}  t={_fmt(c['trgm'])} "
              f"f={_fmt(c['fts'])} n={_fmt(c['jaccard_num'])}  "
              f"{'+'.join(c['via']):<9} {c['nombre']}")


def _fallas(casos, nombres, pesos, umbral, k) -> None:
    print(f"  identificables que no quedaron primeros, y casos fuera del top-{k}:")
    n = 0
    for c in casos:
        top = candidatos(c["filas"], c["nums"], pesos, umbral, k)
        ids = [x["producto_id"] for x in top]
        fuera = c["pid"] not in ids
        if fuera or (not c["ambiguo"] and ids[:1] != [c["pid"]]):
            n += 1
            marca = f"fuera top-{k}" if fuera else "no primero"
            print(f"\n  [{c['pert']} · {marca}{' · ambiguo' if c['ambiguo'] else ''}] "
                  f"{c['consulta']!r}\n    correcto: {nombres[c['pid']]}")
            _listar(top)
    if not n:
        print("  (ninguno)")


def _detalle(casos, nombres, pesos, umbral, k) -> None:
    print("  cada renglón real, sin su propio producto en el catálogo:")
    for c in casos:
        print(f"\n  {c['factura']} #{c['fila']}  {c['consulta']!r}"
              f"\n    su producto (excluido): {nombres[c['pid']]}")
        _listar(candidatos(c["filas"], c["nums"], pesos, umbral, k, excluir=c["pid"]))


def _por_perturbacion(casos, pesos, umbral, k) -> None:
    print(f"  {'perturbación':<17} {'n':>4} {'ident':>5} {'amb':>4} "
          f"{'r@1 id':>6} {'ok@1 a':>6} {f'r@{k}':>6} | {'mostrados':>9} {'vacíos':>6}")
    for pert in PERTURBACIONES:
        sub = [c for c in casos if c["pert"] == pert]
        if not sub:
            continue
        p = medir_positivos(sub, pesos, umbral, k)
        print(f"  {pert:<17} {p['n']:4d} {p['ident']:5d} {p['amb']:4d} "
              f"{_pct(p['r1_ident'])} {_pct(p['ok1_amb'])} {_pct(p['rk'])} | "
              f"{p['neg_mostrados']:9.2f} {_pct(p['neg_vacios'])}")


# ---------------------------------------------------------------------------

def _variantes(a) -> dict[str, tuple[dict[str, float], float]]:
    elegidas = {n: VARIANTES[n] for n in (a.variante or [])}
    if a.pesos or a.umbral is not None:
        pesos = PESOS
        if a.pesos:
            t, f, n = (float(x) for x in a.pesos.split(","))
            pesos = {"trgm": t, "fts": f, "jaccard_num": n}
        umbral = UMBRAL_TRGM if a.umbral is None else a.umbral
        elegidas = {"actual": VARIANTES["actual"], **elegidas, "ad hoc": (pesos, umbral)}
    return elegidas or dict(VARIANTES)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.evaluar")
    ap.add_argument("--variante", action="append", choices=list(VARIANTES),
                    help="una de VARIANTES; repetible. Sin esto, corren todas.")
    ap.add_argument("--pesos", help="variante ad hoc: trgm,fts,num (p. ej. 1,0.5,0.2)")
    ap.add_argument("--umbral", type=float, help="variante ad hoc: umbral de trigramas")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--por-perturbacion", action="store_true",
                    help="desglose de los positivos por tipo de daño")
    ap.add_argument("--fallas", action="store_true",
                    help="lista los casos que no quedaron primeros o quedaron afuera")
    ap.add_argument("--detalle", action="store_true",
                    help="los renglones reales uno por uno, con lo que se mostraría")
    ap.add_argument("--familias", action="store_true",
                    help="casi-duplicados: variantes, hermanas y otra marca, por eje")
    ap.add_argument("--json", help="guarda la cabecera y las métricas en este archivo")
    a = ap.parse_args(argv)

    variantes = _variantes(a)
    umbral_min = min(u for _, u in variantes.values())

    anotacion, rubros = [], {}
    if a.familias:
        try:
            anotacion, rubros = cargar_anotacion(), cargar_rubros()
        except FileNotFoundError as e:
            print(f"falta la anotación: {e.filename}")
            return 1

    try:
        with conexion() as cx:
            cx.read_only = True
            catalogo = cx.execute(
                "SELECT id, nombre, nombre_norm FROM producto ORDER BY id").fetchall()
            if not catalogo:
                print("catálogo vacío: `python -m scripts.catalogo`")
                return 1
            positivos = _positivos(catalogo)
            reales, facturas = _reales(cx)
            casi, ctx = _casi_duplicados(catalogo, anotacion) if a.familias else ([], {})
            for c in positivos + reales + casi:
                c["nums"] = numeros(c["consulta"])
                c["filas"] = filas_crudas(normalizar(c["consulta"]), umbral_min, cx)
            cx.rollback()
    except SinBaseDeDatos as e:
        print(f"error: {e}")
        return 1

    nombres = {p["id"]: p["nombre"] for p in catalogo}
    cabecera = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "catalogo": len(catalogo), "facturas": facturas, "k": a.k,
    }
    print(f"{cabecera['fecha']}   catálogo={len(catalogo)} productos   "
          f"facturas={len(facturas)} ({len(reales)} renglones)   k={a.k}\n")
    print(_cabecera_resumen(a.k))

    resultados = {}
    for nombre, (pesos, umbral) in variantes.items():
        p = medir_positivos(positivos, pesos, umbral, a.k)
        r = medir_reales(reales, pesos, umbral, a.k)
        resultados[nombre] = {"pesos": pesos, "umbral_trgm": umbral,
                              "positivos": p, "reales": r}
        print(_fila_resumen(nombre, p, r))

    for nombre, (pesos, umbral) in variantes.items():
        if not (a.por_perturbacion or a.fallas or a.detalle or a.familias):
            break
        print(f"\n=== {nombre}  pesos={pesos}  umbral={umbral}")
        if a.por_perturbacion:
            _por_perturbacion(positivos, pesos, umbral, a.k)
        if a.familias:
            m = medir_casi(casi, positivos, ctx, pesos, umbral)
            resultados[nombre]["casi_duplicados"] = m
            _imprimir_casi(m)
            ml = medir_listas(positivos, casi, ctx, rubros, pesos, umbral, a.k)
            resultados[nombre]["listas"] = ml["filas"]
            _imprimir_listas(ml, a.k)
        if a.fallas:
            _fallas(positivos, nombres, pesos, umbral, a.k)
            if a.familias:
                _fallas_casi(casi, nombres, m["positivos"]["score"], a.k)
                _fallas_listas(ml)
        if a.detalle:
            _detalle(reales, nombres, pesos, umbral, a.k)

    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({**cabecera, "variantes": resultados}, fh,
                      ensure_ascii=False, indent=2)
        print(f"\nguardado: {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
