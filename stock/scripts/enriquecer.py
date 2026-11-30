"""enriquecer.py — corre `app.facturas.enriquecer` sobre facturas ya procesadas.

    python -m scripts.enriquecer 20260923-161623-3f0fd3
    python -m scripts.enriquecer 20260923-161623-3f0fd3 --lote 5
    python -m scripts.enriquecer --todas
    python -m scripts.enriquecer --todas --refrescar      # CUESTA: llama a la API

Lee `data/facturas/<id>.json` y escribe `data/enriquecido/<id>.json` (o
`<id>__<modelo>.json` con otro `--modelo` que el default). No toca la base ni
la factura. Va por la API de NVIDIA, con la `NVIDIA_API_KEY` de siempre.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.facturas.enriquecer import LOTE, MODELO_ENRIQUECER, enriquecer_factura
from app.base.entorno import DIR_FACTURAS

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _unidad(u: dict | None) -> str:
    return f"{u['valor']:g} {u['unidad']}" if u else "-"


def mostrar(ruta) -> None:
    d = json.loads(ruta.read_text(encoding="utf-8"))
    s = d["stats"]
    print(f"\n## {d['id']}  ({len(d['renglones'])} renglones, {s['llamadas']} llamadas, "
          f"{s['llamadas_cache']} del caché, {s['latencia_s']} s)\n")
    print("| # | descripción | tipo | marca | color | unidad |")
    print("|---|---|---|---|---|---|")
    for r in d["renglones"]:
        print(f"| {r['fila']} | {r['descripcion']} | {r['tipo'] or '-'} | {r['marca'] or '-'} "
              f"| {r['color'] or '-'} | {_unidad(r['unidad'])} |")
    for a in d["avisos"]:
        print(f"- aviso: {a}")
    print(f"\n→ {ruta}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*", help="ids de data/facturas/")
    ap.add_argument("--todas", action="store_true", help="todas las de data/facturas/")
    ap.add_argument("--lote", type=int, default=LOTE)
    ap.add_argument("--modelo", default=MODELO_ENRIQUECER, help="un modelo del catálogo de NVIDIA")
    ap.add_argument("--refrescar", action="store_true", help="ignora el caché y llama a la API")
    args = ap.parse_args()

    ids = args.ids or []
    if args.todas:
        ids = sorted(p.stem for p in DIR_FACTURAS.glob("*.json"))
    if not ids:
        ap.error("pasá uno o más ids, o --todas")

    for id_subida in ids:
        try:
            mostrar(enriquecer_factura(id_subida, args.lote, args.modelo, args.refrescar))
        except LookupError as e:
            print(f"\n## {id_subida}: {e}")


if __name__ == "__main__":
    main()
