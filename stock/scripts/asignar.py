"""asignar.py — ¿cada parte del mensaje va a su pedido abierto?

    python -m scripts.asignar
    python -m scripts.asignar --solo c11.2,x5

Es la medición de la etapa 5.3 del plan de búsqueda conversacional, sin
conversación ni base. `imagenes/asignacion.json` está armado a mano: por cada
mensaje 2 y 3 de los guiones de la mitad que β recibiría (`origen: guion`), los
pedidos abiertos como los dejaría β según los filtros y las facetas del 5.2, y
la asignación esperada. Más 5 mensajes escritos a mano (`origen: extra`) con lo
que los guiones no tienen: elegir por posición, un producto nuevo a mitad de
conversación, sólo agradecer y dos abiertos en orden invertido.

Cada parte esperada es `{pedido, contiene, no_contiene?}`: `pedido` es el
índice en `abiertos` (None, pedido nuevo), y el `texto` que devuelve
`interpretar` tiene que tener todas las palabras de `contiene` y ninguna de
`no_contiene` (con `normalizar()`). Se mide:

  partes       las esperadas que salieron con su pedido y su texto.
  a nuevo      respuestas a un pedido abierto que salieron como pedido nuevo:
               la falla cara, porque β buscaría de cero y perdería el contexto.
  inventadas   partes devueltas que no corresponden a ninguna esperada.
  mensajes     los que salieron enteros bien (todas las partes y ninguna de más).

Además verifica que el primer mensaje de cada caso, sin abiertos, sale del
caché del piso: la llamada de siempre no cambió.

Las llamadas quedan en el caché de `data/interpretar/crudo/`.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys

from app.catalogo.normalizar import normalizar
from app.conversacion.interpretar import interpretar
from scripts.catalogo import DIR_IMAGENES
from scripts.simular import cargar_casos

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RUTA = DIR_IMAGENES / "asignacion.json"
MODELO = "groq:qwen/qwen3.8-27b"   # el del piso
MULTIPLES = {"c11.2", "v03.2"}       # los de los guiones con dos productos


def cargar(ruta=RUTA) -> list[dict]:
    return json.loads(ruta.read_text(encoding="utf-8"))


def _palabras(texto: str) -> set[str]:
    return set(normalizar(texto).split())


def cumple(texto: str, esperada: dict) -> bool:
    """El texto tiene todas las palabras de `contiene` y ninguna de `no_contiene`."""
    ps = _palabras(texto)
    con = {w for c in esperada["contiene"] for w in normalizar(c).split()}
    sin = {w for c in esperada.get("no_contiene", []) for w in normalizar(c).split()}
    return con <= ps and not (sin & ps)


def puntuar(esperado: list[dict], partes: list[dict] | None) -> dict:
    """Las partes esperadas y las devueltas → qué salió bien y qué no."""
    if partes is None:
        return {"bien": 0, "total": len(esperado), "a_nuevo": 0, "inventadas": 0,
                "mensaje_ok": False, "fallas": ["sin respuesta"]}
    usadas, bien, a_nuevo, fallas = set(), 0, 0, []
    for e in esperado:
        i = next((k for k, p in enumerate(partes) if k not in usadas
                  and p["pedido"] == e["pedido"] and cumple(p["texto"], e)), None)
        if i is not None:
            usadas.add(i)
            bien += 1
            continue
        j = next((k for k, p in enumerate(partes) if k not in usadas
                  and p["pedido"] is None and cumple(p["texto"], e)), None)
        if e["pedido"] is not None and j is not None:
            usadas.add(j)
            a_nuevo += 1
            fallas.append(f"respuesta al pedido {e['pedido']} salió como nuevo")
        else:
            fallas.append(f"no salió: pedido {e['pedido']} con {e['contiene']}")
    inventadas = len(partes) - len(usadas)
    if inventadas:
        fallas.append(f"{inventadas} parte(s) de más")
    return {"bien": bien, "total": len(esperado), "a_nuevo": a_nuevo,
            "inventadas": inventadas, "fallas": fallas,
            "mensaje_ok": bien == len(esperado) and not inventadas}


def _parte(p: dict) -> str:
    slots = ", ".join(f"{k}={p[k]}" for k in ("tipo", "marca", "color") if p[k])
    destino = "nuevo" if p["pedido"] is None else f"pedido {p['pedido']}"
    return f"{destino}: {p['texto']!r}" + (f"  ({slots})" if slots else "")


def correr(mensajes: list[dict]) -> list[dict]:
    rs = []
    for m in mensajes:
        r = interpretar(m["mensaje"], modelo=MODELO, abiertos=m["abiertos"])
        p = puntuar(m["esperado"], r["partes"])
        rs.append({**m, "r": r, "p": p})
        abiertos = " | ".join(f"{i}: {a['texto']!r}" for i, a in enumerate(m["abiertos"]))
        estado = "ok" if p["mensaje_ok"] else "FALLA"
        print(f"\n── {m['id']} [{m['origen']}] {estado}   abiertos: {abiertos}")
        print(f"   mensaje: {m['mensaje']!r}")
        for parte in r["partes"] or []:
            print(f"   → {_parte(parte)}")
        if r["partes"] == []:
            print("   → (nada)")
        for f in p["fallas"]:
            print(f"   ✗ {f}")
        for a in r["avisos"]:
            print(f"   aviso: {a}")
        if m["nota"]:
            print(f"   nota: {m['nota']}")
        sys.stdout.flush()
    return rs


def sin_abiertos() -> tuple[int, int]:
    """El primer mensaje de cada caso de la mitad, sin abiertos: (del caché, total)."""
    casos = [c for c in cargar_casos() if c.get("mitad")]
    return sum(interpretar(c["mensajes"][0], modelo=MODELO)["cache"] for c in casos), len(casos)


def resumen(rs: list[dict], cache: tuple[int, int] | None) -> None:
    def suma(xs, k):
        return sum(x["p"][k] for x in xs)
    print(f"\n{'=' * 72}\nResumen — {len(rs)} mensajes, {MODELO}")
    for nombre, xs in (("guion", [x for x in rs if x["origen"] == "guion"]),
                       ("extra", [x for x in rs if x["origen"] == "extra"]),
                       ("todos", rs)):
        if not xs:
            continue
        b, t = suma(xs, "bien"), suma(xs, "total")
        print(f"  {nombre}: partes {b} de {t}" + (f" ({100 * b / t:.0f}%)" if t else "")
              + f", mensajes enteros bien {sum(x['p']['mensaje_ok'] for x in xs)} de {len(xs)}"
              + f", a nuevo {suma(xs, 'a_nuevo')}, de más {suma(xs, 'inventadas')}")
    mult = [x for x in rs if x["id"] in MULTIPLES]
    if mult:
        print(f"  dos productos (c11.2, v03.2): {sum(x['p']['mensaje_ok'] for x in mult)} "
              f"de {len(mult)}")
    if cache:
        print(f"  primer mensaje sin abiertos, del caché del piso: {cache[0]} de {cache[1]}")
    nuevas = [x["r"]["latencia_s"] for x in rs if not x["r"]["cache"] and x["r"]["latencia_s"]]
    print(f"  llamadas: {len(rs)} ({len(rs) - len(nuevas)} del caché)"
          + (f"; latencia media {statistics.mean(nuevas):.2f} s, máx {max(nuevas):.2f} s"
             if nuevas else ""))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.asignar")
    ap.add_argument("--solo", help="ids de mensajes separados por coma")
    a = ap.parse_args(argv)
    mensajes = cargar()
    if a.solo:
        pedidos = set(a.solo.split(","))
        faltan = sorted(pedidos - {m["id"] for m in mensajes})
        if faltan:
            print(f"error: no existen {', '.join(faltan)}")
            return 1
        mensajes = [m for m in mensajes if m["id"] in pedidos]
    rs = correr(mensajes)
    resumen(rs, None if a.solo else sin_abiertos())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
