"""Tests de `app/catalogo/normalizar.py`. Corren sin base y sin Docker.

La pregunta que hacen no es "¿captura este formato?" sino **"¿estos dos
productos quedan separados?"**. Es la que importa para el matching, y es la que
no se rompe cuando aparece un formato nuevo: un formato desconocido no tiene
que parsearse bien, tiene que no colapsar dos productos distintos.

Los pares vienen del ground truth real (`imagenes/respuestaEsperada/`): son
los 14 más confundibles por similitud de trigramas, medidos el 2026-09-18.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from app.catalogo.normalizar import normalizar, numeros


# ---------------------------------------------------------------------------
# normalizar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("crudo, esperado", [
    ("ADHESIVO VINILICO STA X 250 GRS.", "adhesivo vinilico sta x 250 grs"),
    ("ADHESIVO VINILICO STA X250 GRS", "adhesivo vinilico sta x250 grs"),
    ("CUADERNO EPICA Nº 3 FORRADO T.D. AZUL X 100 HJS",
     "cuaderno epica n 3 forrado t d azul x 100 hjs"),
    ("ROLLER BORRABLE FABER-CASTELL MAGIC", "roller borrable faber castell magic"),
    ("PERFORADORA KANGARO 600 (22 HJS)", "perforadora kangaro 600 22 hjs"),
    ("  Papel   A4\n", "papel a4"),
    ("Código Ñandú", "codigo nandu"),
    ("...", ""),
    ("", ""),
])
def test_normalizar(crudo, esperado):
    assert normalizar(crudo) == esperado


@pytest.mark.parametrize("crudo", [
    "ADHESIVO VINILICO STA X 250 GRS.",
    "CUADERNO EPICA Nº 3 FORRADO T.D. AZUL X 100 HJS",
    "CINTA P/REGALO PACKERS DE 20 MM X 50 MTS LISO O",
])
def test_normalizar_es_idempotente(crudo):
    # Lo que se guarda ya está normalizado; si la consulta se normaliza dos
    # veces por accidente tiene que dar lo mismo.
    assert normalizar(normalizar(crudo)) == normalizar(crudo)


# ---------------------------------------------------------------------------
# numeros
# ---------------------------------------------------------------------------

def _d(*xs):
    return [Decimal(str(x)) for x in xs]


@pytest.mark.parametrize("crudo, esperado", [
    ("ADHESIVO VINILICO STA X 250 GRS.", _d(250)),
    ("ADHESIVO VINILICO STA X250 GRS", _d(250)),            # pegado al X
    ("ALB. NEW 15X22X200 LISO", _d(15, 22, 200)),            # tres, sin espacios
    ("ETIQUETA P/ETIQUETADORA IBICO 12 X 21,4 MM 6/8", _d(6, 8, 12, "21.4")),
    ("SQUISHY PALETA HELADO 11X6,5 CM", _d("6.5", 11)),      # coma decimal
    ("VOLEY RUGOSA PELOTA 350gr 247-25-2", _d(2, 25, 247, 350)),
    ("PILA CR2032 X 5 5852", _d(5, 2032, 5852)),            # modelo y código entran
    ("CUADERNO EPICA Nº 3 FORRADO T.D. AZUL X 100 HJS", _d(3, 100)),
    ("PERFORADORA KANGARO 600 (22 HJS)", _d(22, 600)),
    ("SQUISHY TOMATE LOCO RATON", []),
    ("", []),
])
def test_numeros(crudo, esperado):
    assert numeros(crudo) == esperado


def test_numeros_es_multiconjunto():
    assert numeros("10 X 10") == _d(10, 10)


def test_numeros_devuelve_decimal():
    # La columna es `numeric`; psycopg la lee y escribe como Decimal. Si acá
    # saliera float, guardar y comparar serían tipos distintos.
    assert all(isinstance(n, Decimal) for n in numeros("12 X 21,4 MM"))


# ---------------------------------------------------------------------------
# Los pares que los trigramas confunden
# ---------------------------------------------------------------------------
# Jaccard de trigramas entre 0.61 y 0.92: para la similitud de texto son casi
# el mismo string. Dos grupos, según qué los distingue.

# Difieren en una medida, un conteo o un número de modelo. Es lo que la familia
# de regex de presentación iba a atacar formato por formato; `numeros()` los
# separa a todos sin saber qué es cada número.
SEPARADOS_POR_NUMEROS = [
    ("MARCADOR EDDING 360 P/PIZARRA NEGRO",
     "MARCADOR EDDING 160 P/PIZARRA NEGRO"),
    ("CINTA DE PAPEL STIKO FLEXIBLE DE 18 MM. X 50 MT",
     "CINTA DE PAPEL STIKO FLEXIBLE DE 24 MM. X 50 MT"),
    ("ADHESIVO VINILICO STA X 500 GRS.",
     "ADHESIVO VINILICO STA X 250 GRS."),
    ("ADHESIVO UHU UNIVERSAL X 20 ML.",
     "ADHESIVO UHU UNIVERSAL X 35 ML."),
    ("LAPICES DE CERA GIOTTO MAXI NEON X 6 COLORES",
     "LAPICES DE CERA GIOTTO MAXI X 12 COLORES"),
    ("PERFORADORA KANGARO 600 (22 HJS)",
     "PERFORADORA KANGARO 480 (12 HJS)"),
]

# Difieren sólo en el color o la variante: los números son idénticos y ningún
# método numérico puede separarlos. El discriminador es texto —a veces una sola
# letra al final de un string truncado— y `normalizar()` tiene que conservarlo.
MISMOS_NUMEROS = [
    ("CINTA P/REGALO PACKERS DE 20 MM X 50 MTS LISO O",
     "CINTA P/REGALO PACKERS DE 20 MM X 50 MTS LISO B"),
    ("CINTA P/REGALO PACKERS DE 20 MM X 50 MTS LISO O",
     "CINTA P/REGALO PACKERS DE 20 MM X 50 MTS LISO V"),
    ("ROLLER BORRABLE FABER-CASTELL MAGIC CUERPO AZUL",
     "ROLLER BORRABLE FABER-CASTELL MAGIC CUERPO ROSA"),
    ("BOLIGRAFO TRAMA ONO GRIS RT 1 MM TINTA NEGRA",
     "BOLIGRAFO TRAMA ONO NEGRO RT 1 MM TINTA NEGRA"),
    ("CARTULINA ESCOLAR LUMA VERDE OSCURO. 45 X 63 CM",
     "CARTULINA ESCOLAR LUMA VERDE PASTEL. 45 X 63 CM"),
    ("CARTULINA ESCOLAR LUMA VIOLETA 45 X 63 CM.",
     "CARTULINA ESCOLAR LUMA NARANJA. 45 X 63 CM."),
]


@pytest.mark.parametrize("a, b", SEPARADOS_POR_NUMEROS)
def test_los_numeros_separan(a, b):
    assert numeros(a) != numeros(b)


@pytest.mark.parametrize("a, b", MISMOS_NUMEROS)
def test_las_variantes_de_color_no_colapsan(a, b):
    assert numeros(a) == numeros(b)          # acá los números no ayudan...
    assert normalizar(a) != normalizar(b)    # ...y el texto tiene que alcanzar


# ---------------------------------------------------------------------------
# Contra el corpus real, si está a mano
# ---------------------------------------------------------------------------

CORPUS = Path(__file__).resolve().parents[2] / "imagenes" / "respuestaEsperada"


@pytest.mark.skipif(not CORPUS.is_dir(),
                    reason="el corpus vive en ../imagenes, fuera de este repo")
def test_el_corpus_no_colapsa():
    """Ninguna normalización junta dos renglones distintos del ground truth.

    Es la garantía de la que depende el seed del catálogo: un producto por
    renglón, sin deduplicar. Se pasa por `desde_ground_truth` y no por el JSON
    crudo para no repetir acá la tabla de alias de nombres de campo.
    """
    from nucleo.ground_truth import desde_ground_truth

    descripciones = [it["descripcion"]
                     for ruta in sorted(CORPUS.glob("*.json"))
                     for it in desde_ground_truth(ruta)[0]["items"]]
    assert descripciones, "el corpus está vacío"
    assert len({normalizar(d) for d in descripciones}) == len(descripciones)
