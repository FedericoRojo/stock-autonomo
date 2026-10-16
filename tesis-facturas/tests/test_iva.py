"""Pruebas de `detectar_iva`, con documentos sintéticos.

Como `test_fusion.py`, importa sólo `nucleo`: corre con `requirements.txt`
pelado, sin paddle, sin openai y sin API key.

Los números de `prueba_no_incluido` son los de `factura5`, que es una factura A
con el IVA discriminado: la suma de las filas da el neto, y el neto × 1,21 da
el total.

    python -m tests.test_iva
"""

import sys

from nucleo.esquema import CAMPOS_ITEM, documento_vacio
from nucleo.evaluacion import detectar_iva

FALLOS = []


def check(nombre, condicion, detalle=""):
    if condicion:
        print(f"  ok   {nombre}")
    else:
        print(f"  FALLA {nombre}  {detalle}")
        FALLOS.append(nombre)


def item(codigo, importe):
    """Un item canónico mínimo: alcanza para sumar."""
    it = {campo: None for campo in CAMPOS_ITEM}
    it["codigo"] = codigo
    it["importe"] = importe
    return it


def factura(importes, total):
    doc = documento_vacio()
    doc["items"] = [item(f"A{i}", imp) for i, imp in enumerate(importes)]
    doc["totales"]["total"] = total
    return doc


def prueba_incluido():
    print("\nlas filas suman el total — el IVA ya está en los precios")
    r = detectar_iva(factura([1000.0, 210.0], 1210.0))
    check("iva_incluido", r == "iva_incluido", r)
    r = detectar_iva(factura([1000.0, 210.0], 1210.80))
    check("tolera el redondeo del pie", r == "iva_incluido", r)


def prueba_no_incluido():
    print("\nlas filas × 1,21 dan el total — factura A")
    r = detectar_iva(factura([100000.0, 50061.71], 181574.67))
    check("iva_no_incluido", r == "iva_no_incluido", r)


def prueba_indistinguible():
    print("\nninguna de las dos cuentas cierra")
    r = detectar_iva(factura([1000.0], 1500.0))
    check("ni suma ni suma × 1,21", r == "indistinguible", r)
    # factura4: descuento global, que la regla no mira
    r = detectar_iva(factura([12396.70], 13500.01))
    check("factura con descuento global", r == "indistinguible", r)


def prueba_datos_faltantes():
    print("\nsin datos para decidir")
    r = detectar_iva(factura([1000.0], None))
    check("sin total", r == "indistinguible", r)
    r = detectar_iva(factura([], 1210.0))
    check("sin items", r == "indistinguible", r)
    r = detectar_iva(factura([None, None], 1210.0))
    check("items sin importe", r == "indistinguible", r)


if __name__ == "__main__":
    prueba_incluido()
    prueba_no_incluido()
    prueba_indistinguible()
    prueba_datos_faltantes()
    print(f"\n{'TODO OK' if not FALLOS else f'{len(FALLOS)} FALLA(S)'}")
    sys.exit(1 if FALLOS else 0)
