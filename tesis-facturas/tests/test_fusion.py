"""Pruebas de la fusión de hojas, con documentos sintéticos.

Por qué sintéticos: probar esto contra el corpus real costaría una llamada paga
por hoja y por corrida, y encima la llamada no es determinista, así que un test
que dependiera de ella fallaría por el humor del modelo y no por el código.

Este archivo importa **sólo `nucleo.fusion`**, a diferencia de
`test_estandarizar.py`, que entra por `ocr.banco`. Es a propósito: la fusión es
contrato puro, así que esto corre con `requirements.txt` pelado — sin paddle, sin
openai y sin API key.

Los números de `prueba_dos_hojas` son los de `factura2`, que es el caso real que
motivó el módulo: 44 items en la hoja 1, cero en la hoja 2, y un `TRANSPORTE` en
el recuadro de la hoja 1 que el modelo lee como si fuera el total.

    python -m tests.test_fusion

(con `-m` y desde la raíz: `python tests/test_fusion.py` no encuentra `nucleo`,
porque con esa forma el que entra al `sys.path` es `tests/` y no la raíz.)
"""

import sys

from nucleo.esquema import CAMPOS_ITEM, documento_vacio
from nucleo.fusion import fusionar

FALLOS = []


def check(nombre, condicion, detalle=""):
    if condicion:
        print(f"  ok   {nombre}")
    else:
        print(f"  FALLA {nombre}  {detalle}")
        FALLOS.append(nombre)


def item(codigo, importe):
    """Un item canónico mínimo: alcanza para contar y para sumar."""
    it = {campo: None for campo in CAMPOS_ITEM}
    it["codigo"] = codigo
    it["descripcion"] = f"ARTICULO {codigo}"
    it["importe"] = importe
    return it


def hoja(items=(), **totales):
    """Un `doc` canónico con estos items y estos totales. El resto en None."""
    doc = documento_vacio()
    doc["items"] = list(items)
    doc["totales"].update(totales)
    return doc


def prueba_identidad():
    print("\nuna sola hoja — la fusión no puede moverla")
    original = hoja([item("A", 100.0), item("B", 50.0)],
                    neto=150.0, total=181.5, iva=31.5, iva_incluido=False)
    doc, avisos = fusionar([original])
    check("devuelve el mismo doc", doc == original, doc)
    check("sin avisos", avisos == [], avisos)
    doc["items"].append(item("C", 1.0))
    check("es una copia, no el mismo objeto", len(original["items"]) == 2)


def prueba_dos_hojas():
    print("\ndos hojas, la segunda sin items — el caso de factura2")
    h1 = hoja([item(str(n), 100.0) for n in range(44)], iva_incluido=False)
    h2 = hoja([], neto=391868.27, iva=82292.32, total=474160.61)
    doc, avisos = fusionar([h1, h2])
    check("44 + 0 = 44 items", len(doc["items"]) == 44, len(doc["items"]))
    check("el total es el de la hoja 2", doc["totales"]["total"] == 474160.61,
          doc["totales"])
    check("el iva es el de la hoja 2", doc["totales"]["iva"] == 82292.32)
    check("sin avisos: la hoja 1 no traía recuadro", avisos == [], avisos)


def prueba_transporte():
    print("\nla hoja 1 trae el TRANSPORTE leído como total — el error a evitar")
    h1 = hoja([item("A", 391888.96)], total=391868.27)
    h2 = hoja([], neto=391868.27, iva=82292.32, total=474160.61)
    doc, avisos = fusionar([h1, h2])
    check("NO gana el transporte", doc["totales"]["total"] == 474160.61,
          doc["totales"]["total"])
    check("avisa que descartó el recuadro de la hoja 1",
          any("hoja 1" in a and "descartaron" in a for a in avisos), avisos)


def prueba_iva_incluido_sobrevive():
    print("\n`iva_incluido` sobrevive aunque su bloque se descarte")
    h1 = hoja([item("A", 100.0)], iva_incluido=False)
    h2 = hoja([], neto=100.0, total=121.0)
    doc, avisos = fusionar([h1, h2])
    check("lo conserva de la hoja 1", doc["totales"]["iva_incluido"] is False,
          doc["totales"]["iva_incluido"])
    check("sin aviso: nadie se contradijo", avisos == [], avisos)


def prueba_iva_incluido_contradictorio():
    print("\ndos hojas que no coinciden en `iva_incluido`")
    h1 = hoja([item("A", 100.0)], iva_incluido=False)
    h2 = hoja([], total=121.0, iva_incluido=True)
    doc, avisos = fusionar([h1, h2])
    check("avisa la contradicción",
          any("iva_incluido" in a for a in avisos), avisos)
    check("queda el de la última", doc["totales"]["iva_incluido"] is True)


def prueba_sin_totales():
    print("\nninguna hoja trajo el recuadro")
    doc, avisos = fusionar([hoja([item("A", 100.0)]), hoja([item("B", 50.0)])])
    check("2 items igual", len(doc["items"]) == 2)
    check("todos los totales en None",
          all(v is None for v in doc["totales"].values()), doc["totales"])
    check("avisa", any("ninguna hoja" in a for a in avisos), avisos)


def prueba_hoja_repetida():
    print("\nla misma foto subida dos veces")
    items = [item("A", 100.0), item("B", 50.0)]
    doc, avisos = fusionar([hoja(list(items)), hoja(list(items), total=150.0)])
    check("no deduplica: 4 items", len(doc["items"]) == 4, len(doc["items"]))
    check("pero avisa", any("misma foto" in a for a in avisos), avisos)


def prueba_sin_hojas():
    print("\nlista vacía — no puede romper")
    doc, avisos = fusionar([])
    check("devuelve el molde vacío", doc == documento_vacio(), doc)
    check("avisa", len(avisos) == 1, avisos)


if __name__ == "__main__":
    prueba_identidad()
    prueba_dos_hojas()
    prueba_transporte()
    prueba_iva_incluido_sobrevive()
    prueba_iva_incluido_contradictorio()
    prueba_sin_totales()
    prueba_hoja_repetida()
    prueba_sin_hojas()
    print(f"\n{'TODO OK' if not FALLOS else str(len(FALLOS)) + ' FALLAS: ' + ', '.join(FALLOS)}")
    sys.exit(1 if FALLOS else 0)
