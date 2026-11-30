"""banco.py — la curva de aprendizaje, sobre el corpus dos veces.

    python -m scripts.banco                        reset + tres pasadas + tabla
    python -m scripts.banco --perturbacion typo    otro daño en la tercera
    python -m scripts.banco -k 3

Qué mide
--------
El sistema aprende confirmando: cada confirmación escribe un alias, y la
siguiente factura del mismo proveedor con el mismo código no llega al texto.
Para mostrar eso hace falta que un producto aparezca DOS veces, y el corpus no
tiene ninguno repetido. Así que el banco juega el corpus dos veces:

    pasada 1  primera vez     catálogo vacío. Todo es nuevo. Lo que se mide es
                              cuántas veces el sistema propuso algo para un
                              producto que no existía: falsos positivos.
    pasada 2  recompra        los mismos renglones, con código. Tiene que
                              resolver por alias el 100%: es el mecanismo.
    pasada 3  recompra sin    los mismos renglones, SIN código y con la
              código          descripción dañada (`--perturbacion`). Simula que
                              el modelo no leyó el código: ¿el texto encuentra
                              lo que se confirmó antes? Es la pregunta no
                              trivial, y la que mide el costo de perder el
                              código.

Lo que esto es y lo que no. Es una demostración del MECANISMO con datos
reales del corpus; no es una medición de recompras reales, porque no las hay.
La curva real —recall contra número de confirmaciones, sobre facturas de meses
distintos— espera al histórico. El banco es la infraestructura que ese
histórico va a usar tal cual: las mismas llamadas, las mismas métricas, leídas
de la misma tabla.

De dónde salen los números
--------------------------
De `busqueda`, no de contadores propios. `confirmar()` escribe ahí lo que
`buscar()` propuso para cada renglón y dónde quedó lo elegido; el banco lo lee
igual que lo leería sobre facturas de producción. Si el log no alcanza para
medir, el log está mal, y conviene enterarse acá.

Deja la base en el estado en que terminó (tres confirmaciones por factura,
stock sumado tres veces). Para volver al catálogo de prueba:
`scripts.db reset` + `scripts.catalogo`.
"""

from __future__ import annotations

import argparse
import sys

from app.catalogo.buscar import PESOS
from app.facturas.confirmar import confirmar
from app.base.db import SinBaseDeDatos, conexion
from scripts import db as base
from scripts.catalogo import Abortar, cargar
from scripts.perturbaciones import PERTURBACIONES

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

Verdad = dict[tuple[str, int], int]     # (factura, fila) → producto_id


def pasada(nombre: str, facturas: list, k: int, verdad: Verdad | None = None,
           sin_codigo: bool = False, perturbar=None) -> Verdad:
    """Confirma el corpus entero como `banco-<nombre>-<factura>`.

    Sin `verdad`, todo es producto nuevo (primera vez). Con `verdad`, cada
    renglón se confirma contra el producto que le tocó la primera vez: es el
    oráculo, y sale de `renglon_factura`, no de memoria.
    """
    salida: Verdad = {}
    for factura, prov, items in facturas:
        id_subida = f"banco-{nombre}-{factura}"
        leidos = [dict(it,
                       codigo=None if sin_codigo else it["codigo"],
                       descripcion=(perturbar(it["descripcion"])
                                    if perturbar and it["descripcion"]
                                    else it["descripcion"]))
                  for it in items]
        if verdad is None:
            renglones = [{"fila": i, "item": it,
                          "nuevo": {"nombre": it["descripcion"]}}
                         for i, it in enumerate(items)]
        else:
            renglones = [{"fila": i, "item": it,
                          "producto_id": verdad[(factura, i)]}
                         for i, it in enumerate(items)]
        confirmar(id_subida, prov["id"], leidos, renglones, k=k)

        with conexion() as cx:
            for f in cx.execute("SELECT fila, producto_id FROM renglon_factura "
                                "WHERE id_subida = %s", (id_subida,)).fetchall():
                salida[(factura, f["fila"])] = f["producto_id"]
    return salida


_METRICAS = """
    SELECT count(*)                                            AS n,
           count(*) FILTER (WHERE via_alias)                    AS via_alias,
           count(*) FILTER (WHERE rank_elegido = 1)             AS top1,
           count(*) FILTER (WHERE rank_elegido IS NOT NULL)     AS topk,
           count(*) FILTER (WHERE jsonb_array_length(candidatos) > 0
                              AND rank_elegido IS NULL)         AS propuso_otra_cosa
      FROM busqueda
     WHERE id_subida LIKE %s
"""


def medir(patron: str) -> dict:
    with conexion() as cx:
        return cx.execute(_METRICAS, (patron,)).fetchone()


def _fila(etiqueta: str, m: dict) -> str:
    n = m["n"] or 1
    return (f"{etiqueta:<34} {m['n']:>3}   {m['via_alias'] / n:6.3f}   "
            f"{m['top1'] / n:6.3f}   {m['topk'] / n:6.3f}   "
            f"{m['propuso_otra_cosa'] / n:6.3f}")


def correr(perturbacion: str, k: int) -> None:
    base.reset()
    facturas = cargar()
    print(f"\ncorpus: {len(facturas)} facturas, "
          f"{sum(len(i) for _, _, i in facturas)} renglones   "
          f"pesos: {PESOS}   k={k}\n")

    verdad = pasada("p1", facturas, k)
    pasada("p2", facturas, k, verdad)
    pasada("p3", facturas, k, verdad, sin_codigo=True,
           perturbar=PERTURBACIONES[perturbacion])

    print(f"{'pasada':<34} {'n':>3}   {'alias':>6}   {'rec@1':>6}   "
          f"{'rec@k':>6}   {'otra':>6}")
    print(_fila("1. primera vez (todo nuevo)", medir("banco-p1-%")))
    print(_fila("2. recompra, con código", medir("banco-p2-%")))
    print(_fila(f"3. recompra sin código, {perturbacion}", medir("banco-p3-%")))
    print()
    print("  alias  fracción resuelta por (proveedor, codigo) exacto, sin mirar texto")
    print("  rec@1  el producto correcto quedó primero          (pasada 1: no aplica, todo es nuevo)")
    print("  rec@k  el producto correcto estaba entre los k")
    print("  otra   propuso candidatos y el correcto no estaba: en la pasada 1, falsos")
    print("         positivos sobre productos nuevos; en la 3, fallas del texto")

    print(f"\n{'pasada 3, por factura':<34} {'n':>3}   {'alias':>6}   {'rec@1':>6}   "
          f"{'rec@k':>6}   {'otra':>6}")
    for factura, prov, _ in facturas:
        print(_fila(f"   {factura} ({prov['nombre']})", medir(f"banco-p3-{factura}")))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.banco")
    ap.add_argument("--perturbacion", default="combinada",
                    choices=sorted(PERTURBACIONES))
    ap.add_argument("-k", type=int, default=5)
    a = ap.parse_args(argv)
    try:
        correr(a.perturbacion, a.k)
    except (SinBaseDeDatos, Abortar) as e:
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
