"""catalogo.py — sembrar el catálogo desde el ground truth.

    python -m scripts.catalogo             lee ../imagenes, escribe producto y alias
    python -m scripts.catalogo <carpeta>   otra carpeta con la misma estructura
    python -m scripts.catalogo --sin-alias sin los alias de cliente (ablación)

Aparte de `scripts.db reset`, a propósito. `reset` deja la base en el estado
conocido del que arranca cada medición, y para el banco que mide la curva de
aprendizaje ese estado es CATÁLOGO VACÍO: la gracia es ver cómo se llena con
las confirmaciones. Este comando es la otra punta —el catálogo ya lleno, sin
pagar una llamada al modelo ni pasar por la pantalla— y sirve para desarrollar
y medir `buscar()` desde el primer día. Por eso corren separados, y por eso
esto no es idempotente: exige el catálogo vacío y te manda a `reset` si no.

Lee `imagenes/respuestaEsperada/*.json` (el ground truth, cargado a mano) y
`imagenes/proveedores.json` (factura → nombre de proveedor, también a mano), y
escribe:

  producto   uno por renglón, sin deduplicar. Verificado: las 68 descripciones
             son distintas entre sí, así que el mapeo es 1:1 (el test
             `test_el_corpus_no_colapsa` lo vigila). `nombre` es la descripción
             cruda, truncada y todo; `nombre_norm` y `numeros` los calcula
             `crear_producto()`, no este script.
  alias      (proveedor, codigo) → producto, origen='seed'. Cuando el renglón
             trae además un `codigo_proveedor` DISTINTO entra una segunda fila
             con campo='codigo_proveedor'; cuando es el mismo string (las 12
             filas de uju) entra una sola, porque la PK no admite el mismo
             string dos veces.

`renglon_factura` queda vacía: la escribe `confirmar()`, no el seed.

Los atributos (tipo, marca, color, contenido) salen de
`imagenes/atributos_catalogo.json`, anotado a mano con las mismas reglas que
el prompt de `app/facturas/enriquecer.py` y revisado antes de entrar. Se buscan por la
descripción exacta y se guardan con `atributos_origen='seed'`. Sin el archivo,
o sin una entrada, el producto se siembra igual, sin atributos: el seed no
llama a ningún modelo y sigue corriendo sin red.

Pasa por `desde_ground_truth()` de `nucleo/ground_truth.py` y no por el JSON
crudo: cada factura usa sus propios nombres de campo (`producto`, `articulo`,
`neto_total`) y la tabla de alias que los traduce ya existe allá. Repetirla acá
sería la segunda definición de la misma cosa.

Cada alta es su propia transacción (`crear_producto` y `vincular` abren su
conexión). Si el script falla a mitad, el catálogo queda a medias: la
recuperación es `reset` y de nuevo, que es para lo que `reset` es gratis.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from nucleo.ground_truth import desde_ground_truth
from nucleo.texto import clave

from app.catalogo import catalogo
from app.base.db import SinBaseDeDatos, conexion

# Mismo motivo que en `scripts/db.py`: la consola de Windows es cp1252 y las
# descripciones traen `Nº` y acentos.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DIR_IMAGENES = Path(__file__).resolve().parents[2] / "imagenes"


class Abortar(Exception):
    """Algo que quien corre el script tiene que arreglar antes de reintentar."""


def cargar(carpeta: Path = DIR_IMAGENES) -> list[tuple[str, dict, list[dict]]]:
    """El ground truth listo para usar: `[(factura, proveedor, items), ...]`.

    En orden de nombre de archivo, con el proveedor ya resuelto contra la base
    y los items en el esquema canónico. Lo comparten el seed y el banco
    (`scripts/banco.py`): los dos tienen que leer exactamente el mismo corpus.
    """
    facturas = carpeta / "respuestaEsperada"
    ruta_mapeo = carpeta / "proveedores.json"
    if not facturas.is_dir() or not ruta_mapeo.is_file():
        raise Abortar(f"en {carpeta} faltan respuestaEsperada/ o proveedores.json")
    mapeo = json.loads(ruta_mapeo.read_text(encoding="utf-8"))

    # El mapeo trae nombres ("Ale"); la base, claves ("ale"). Se resuelve por
    # `clave()` para que la diferencia de mayúsculas no invente un proveedor.
    por_clave = {p["clave"]: p for p in catalogo.listProveedor()}

    salida = []
    for ruta in sorted(facturas.glob("*.json")):
        nombre_prov = mapeo.get(ruta.stem)
        if nombre_prov is None:
            raise Abortar(f"{ruta.name} no está en {ruta_mapeo.name}")
        prov = por_clave.get(clave(nombre_prov))
        if prov is None:
            raise Abortar(f"{ruta.name}: el proveedor {nombre_prov!r} no está en "
                          f"la base. Agregalo a db/proveedores.json y corré "
                          f"`python -m scripts.db seed`")
        doc, _ = desde_ground_truth(ruta)
        salida.append((ruta.stem, prov, doc["items"]))
    return salida


def atributos(carpeta: Path = DIR_IMAGENES) -> dict[str, dict]:
    """`descripcion → {tipo, marca, color, contenido}` de `atributos_catalogo.json`.

    Vacío si el archivo no está. `dudoso` y `nota` son para quien lo revisa y
    no entran a la base.
    """
    ruta = carpeta / "atributos_catalogo.json"
    if not ruta.is_file():
        print(f"aviso: no está {ruta.name}; el catálogo se siembra sin atributos")
        return {}
    return {e["descripcion"]: {k: e.get(k) for k in ("tipo", "marca", "color", "contenido")}
            for e in json.loads(ruta.read_text(encoding="utf-8"))}


def alias_texto(carpeta: Path = DIR_IMAGENES) -> dict[str, list[str]]:
    """`nombre → [alias coloquiales]` de `alias_catalogo.json` (etapa 1.1).

    Lo propone `scripts/alias.py` y se revisa a mano. Vacío si el archivo no
    está: el catálogo se siembra igual, sin alias, como con los atributos.
    """
    ruta = carpeta / "alias_catalogo.json"
    if not ruta.is_file():
        print(f"aviso: no está {ruta.name}; el catálogo se siembra sin alias de cliente")
        return {}
    return {e["nombre"]: e.get("alias") or []
            for e in json.loads(ruta.read_text(encoding="utf-8"))}


def sembrar(carpeta: Path = DIR_IMAGENES, con_alias: bool = True) -> tuple[int, int]:
    """Siembra el catálogo. Devuelve (productos, aliases) escritos.

    `con_alias=False` deja `alias_texto` y `texto_busqueda` vacíos aunque esté
    `alias_catalogo.json`: es la mitad "sin alias" de la ablación de la etapa 1.
    """
    with conexion() as cx:
        n = cx.execute("SELECT count(*) AS n FROM producto").fetchone()["n"]
    if n:
        raise Abortar(f"el catálogo ya tiene {n} productos. "
                      f"`python -m scripts.db reset` primero")

    coloquiales = alias_texto(carpeta) if con_alias else {}
    anotados = atributos(carpeta)
    total_p = total_a = 0
    for factura, prov, items in cargar(carpeta):
        ruta = Path(f"{factura}.json")   # sólo para los mensajes
        productos = aliases = 0
        for i, it in enumerate(items):
            if not it["descripcion"]:
                raise Abortar(f"{ruta.name} fila {i}: renglón sin descripción")
            attrs = anotados.get(it["descripcion"])
            if anotados and attrs is None:
                print(f"  {ruta.name} fila {i}: sin atributos anotados")
            prod = catalogo.crear_producto(it["descripcion"], attrs, origen="seed")
            productos += 1
            if it["descripcion"] in coloquiales:
                catalogo.fijar_alias_texto(prod["id"], coloquiales[it["descripcion"]])

            codigo, cod_prov = it["codigo"], it["codigo_proveedor"]
            if codigo:
                catalogo.vincular(prov["id"], codigo, prod["id"],
                                  campo="codigo", origen="seed")
                aliases += 1
            if cod_prov and cod_prov != codigo:
                catalogo.vincular(prov["id"], cod_prov, prod["id"],
                                  campo="codigo_proveedor", origen="seed")
                aliases += 1
            if not codigo and not cod_prov:
                # Sin código no hay alias: el producto existe pero la próxima
                # factura de este proveedor no lo va a encontrar por el paso 1.
                print(f"  {ruta.name} fila {i}: sin código, queda sin alias")

        print(f"{ruta.name:<14} {prov['nombre']:<13} "
              f"{productos:>3} productos  {aliases:>3} alias")
        total_p += productos
        total_a += aliases

    print(f"total: {total_p} productos, {total_a} alias")
    return total_p, total_a


def main(argv: list[str]) -> int:
    con_alias = "--sin-alias" not in argv
    argv = [a for a in argv if a != "--sin-alias"]
    if len(argv) > 1:
        print("uso: python -m scripts.catalogo [--sin-alias] [carpeta]")
        return 2
    try:
        sembrar(Path(argv[0]) if argv else DIR_IMAGENES, con_alias)
    except (SinBaseDeDatos, Abortar) as e:
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
