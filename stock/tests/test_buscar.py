"""Tests de `app/catalogo/buscar.py`.

Dos partes. `jaccard` y `combinar` son puras y corren siempre. El resto va
contra la base con el catálogo sembrado (`scripts.db reset` +
`scripts.catalogo`) y se saltea si no está: los tests no levantan Docker.

La suite de positivos sintéticos
--------------------------------
Para medir si la búsqueda encuentra lo que tiene que encontrar hacen falta
pares (consulta, producto correcto), y el corpus no tiene ninguno: ningún
producto aparece dos veces. La salida es fabricar las consultas a partir de
los productos mismos, dañándolos como los daña la realidad —el truncado a
ancho de columna, el espacio que el modelo saca, el typo de lectura—, y como
se sabe de qué producto salió cada una, la respuesta correcta es conocida.
Precedente: el data augmentation de Ditto (Li et al., PVLDB 2021).

Lo que mide y lo que no. Mide que el candidato correcto entra (recall@5) y que
queda primero (recall@1) frente a daños que inventamos nosotros. NO mide el
recall real: eso espera a que haya recompras. Y con 68 productos el top-5 es
generoso; la suite vale más a medida que el catálogo crece.

Los umbrales son guardas de regresión, no objetivos: están apenas por debajo
de lo medido el 2026-09-18 con los `PESOS` del baseline
(trgm 1.0, fts 0.5, jaccard_num 0.5):

    perturbación       n   recall@5  recall@1   qué simula
    identidad         68    1.000     1.000     el nombre tal cual
    truncar_70        68    1.000     0.897     corte a ancho de columna, a mitad de token
    sin_ultimo_token  68    1.000     0.941     lo último que se pierde en un corte
    compacto          62    1.000     1.000     `X 250 GRS.` → `X250GRS`
    minusculas        68    1.000     1.000     otro proveedor, otra grafía
    typo              68    1.000     1.000     una letra mal leída
    plural            63    1.000     1.000     `ADHESIVO` → `ADHESIVOS` (stemming)
    combinada         68    1.000     0.868     truncar_70 + compacto + minúsculas

Las fallas de recall@1 en `truncar_70` y `sin_ultimo_token` son todas casos
donde el daño se llevó lo que discriminaba —el número, o la letra del color—
y la consulta quedó genuinamente ambigua entre 2 o 3 productos. Ahí lo que
importa es que los tres entren, y entran. Ése es el costo del truncado que el
relevamiento dice que nadie midió: 7 de 68 al 70%.

Lo que la ablación ya dice sobre esta suite: `jaccard_num=0` baja `compacto`
a 0.968 de recall@1 (dos productos que sólo se distinguen por la medida);
`fts=0` baja `truncar_70` a 0.882. Ver los números con
`python -m pytest tests/test_buscar.py -s`.

Las consultas salen sólo de los 68 productos sembrados (los de
`anotacion_productos.json`), aunque la búsqueda corre sobre todo el catálogo.
Desde el 02/10/2026 la base tiene además los productos cargados con la app, y
usarlos como consultas cambia el n y los números contra los que se fijaron los
umbrales (`truncar_70` baja a 0.854 de recall@1 y `combinada` a 0.835 con 103).
Con las consultas del seed los recall@1 siguen iguales a los de la tabla;
`combinada` baja a 0.985 de recall@5 (uno de 68), sobre el umbral de 0.98.
Si se amplía el seed, se recalibra sobre todo.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.catalogo.buscar import buscar, combinar, jaccard
from app.base.db import SinBaseDeDatos, conexion
from scripts.evaluar import cargar_anotacion
from scripts.perturbaciones import PERTURBACIONES


def _d(*xs):
    return [Decimal(str(x)) for x in xs]


# ---------------------------------------------------------------------------
# Puras: sin base
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, esperado", [
    (_d(250), _d(250), 1.0),
    (_d(250), _d(500), 0.0),
    (_d(20, 50), _d(20), 0.5),
    (_d(10, 10), _d(10), 0.5),          # multiconjunto: [10, 10] no es [10]
    ([], _d(1), None),                  # se abstiene, no da 0
    (_d(1), [], None),
    ([], [], None),
])
def test_jaccard(a, b, esperado):
    assert jaccard(a, b) == esperado


def _fila(pid, trgm, fts, nums, **via):
    return {"producto_id": pid, "nombre": f"p{pid}", "numeros": nums,
            "trgm": trgm, "fts": fts, **via}


def test_combinar_ordena_y_rankea():
    filas = [_fila(1, 0.5, 0.02, _d(250), via_trgm=True),
             _fila(2, 0.9, 0.04, _d(500), via_trgm=True, via_fts=True)]
    c = combinar(filas, _d(250), {"trgm": 1.0, "fts": 0.5, "jaccard_num": 0.5})
    assert [x["producto_id"] for x in c] == [2, 1]
    assert [x["rank"] for x in c] == [1, 2]
    assert c[0]["fts"] == 1.0 and c[1]["fts"] == 0.5     # normalizado por el máximo
    assert c[0]["via"] == ["trgm", "fts"] and c[1]["via"] == ["trgm"]


def test_combinar_se_abstiene_sin_numeros():
    # El de arriba no tiene números: jaccard None, y el score es sólo texto.
    filas = [_fila(1, 0.8, 0.0, []), _fila(2, 0.8, 0.0, _d(9))]
    c = combinar(filas, _d(9), {"trgm": 1.0, "fts": 0.5, "jaccard_num": 0.5})
    por_id = {x["producto_id"]: x for x in c}
    assert por_id[1]["jaccard_num"] is None and por_id[1]["score"] == 0.8
    assert por_id[2]["jaccard_num"] == 1.0 and por_id[2]["score"] == 1.3


def test_combinar_piso_de_ts_rank_es_cero():
    # Nadie tiene dos términos del full-text: ts_rank devuelve su piso de
    # 1e-20 y normalizar por el máximo daría 1.0 a todos.
    filas = [_fila(1, 0.6, 1e-20, []), _fila(2, 0.5, 1e-20, [])]
    assert [x["fts"] for x in combinar(filas, [])] == [0.0, 0.0]
    # Con uno real al lado, el piso tampoco suma.
    filas = [_fila(1, 0.6, 1e-20, []), _fila(2, 0.5, 0.05, [])]
    assert {x["producto_id"]: x["fts"] for x in combinar(filas, [])} == {1: 0.0, 2: 1.0}


def test_combinar_desempata_por_id():
    filas = [_fila(7, 0.5, 0.0, []), _fila(3, 0.5, 0.0, [])]
    assert [x["producto_id"] for x in combinar(filas, [])] == [3, 7]


def test_un_peso_en_cero_apaga_la_senal():
    filas = [_fila(1, 0.5, 0.0, _d(250)), _fila(2, 0.6, 0.0, _d(500))]
    con = combinar(filas, _d(250), {"trgm": 1.0, "fts": 0.0, "jaccard_num": 1.0})
    sin = combinar(filas, _d(250), {"trgm": 1.0, "fts": 0.0, "jaccard_num": 0.0})
    assert con[0]["producto_id"] == 1 and sin[0]["producto_id"] == 2


def test_consulta_vacia_no_toca_la_base():
    assert buscar("") == {"via_alias": False, "factor": None, "candidatos": []}
    assert buscar("...") == {"via_alias": False, "factor": None, "candidatos": []}


# ---------------------------------------------------------------------------
# Contra el catálogo sembrado
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def catalogo() -> list[dict]:
    """Los productos sembrados que están en la base (ver el encabezado)."""
    sembrados = {a["nombre"] for a in cargar_anotacion()}
    try:
        with conexion() as cx:
            filas = cx.execute("SELECT id, nombre FROM producto ORDER BY id").fetchall()
    except SinBaseDeDatos as e:
        pytest.skip(f"sin base: {e}")
    filas = [f for f in filas if f["nombre"] in sembrados]
    if not filas:
        pytest.skip("catálogo vacío: `python -m scripts.catalogo`")
    return filas


def test_alias_exacto_corta_la_cascada(catalogo):
    with conexion() as cx:
        a = cx.execute("SELECT proveedor_id, codigo, producto_id FROM alias "
                       "ORDER BY proveedor_id, codigo LIMIT 1").fetchone()
    r = buscar("cualquier cosa", proveedor_id=a["proveedor_id"], codigo=a["codigo"])
    assert r["via_alias"]
    assert [c["producto_id"] for c in r["candidatos"]] == [a["producto_id"]]
    assert r["candidatos"][0]["via"] == ["alias"]
    assert r["factor"] == 1              # el seed no sabe cómo se vende cada cosa


def test_codigo_desconocido_cae_al_texto(catalogo):
    r = buscar("ADHESIVO VINILICO STA X 250 GRS.", proveedor_id=1, codigo="no-existe")
    assert not r["via_alias"] and r["factor"] is None
    assert r["candidatos"][0]["nombre"] == "ADHESIVO VINILICO STA X 250 GRS."


def test_los_numeros_desempatan(catalogo):
    # El par del plan: 0.765 de similitud de trigramas entre 250 y 500.
    c = buscar("ADHESIVO VINILICO STA X250 GRS")["candidatos"]
    assert c[0]["nombre"].endswith("250 GRS.") and c[0]["jaccard_num"] == 1.0
    assert c[1]["nombre"].endswith("500 GRS.") and c[1]["jaccard_num"] == 0.0


def test_un_numero_solo_no_trae_candidatos(catalogo):
    # 250 está en el catálogo (ADHESIVO ... X 250 GRS.), pero compartir un
    # número sin nada de texto no es evidencia de nada: no se rellena.
    assert buscar("qqqq 250")["candidatos"] == []


def test_las_senales_son_json(catalogo):
    # Lo que devuelve va a `busqueda.candidatos` (jsonb) tal cual.
    import json
    json.dumps(buscar("cinta 20 mm")["candidatos"])


# --- positivos sintéticos ---------------------------------------------------
# Las perturbaciones viven en `scripts/perturbaciones.py` porque el banco usa
# las mismas: el recall de acá y el de allá tienen que ser comparables.

# (recall@5, recall@1). Guardas de regresión: ver el encabezado.
UMBRAL = {
    "identidad": (1.0, 1.0),
    "truncar_70": (0.98, 0.88),
    "sin_ultimo_token": (0.98, 0.93),
    "compacto": (0.98, 0.98),
    "minusculas": (0.98, 0.98),
    "typo": (0.98, 0.98),
    "plural": (0.98, 0.98),
    "combinada": (0.98, 0.85),
}


@pytest.mark.parametrize("nombre", list(PERTURBACIONES))
def test_positivos_sinteticos(catalogo, nombre):
    danar = PERTURBACIONES[nombre]
    casos = [(p["id"], p["nombre"], danar(p["nombre"])) for p in catalogo]
    if nombre != "identidad":
        # Sólo cuenta donde el daño cambió algo: un nombre que ya medía menos
        # que el corte no es un caso de truncado.
        casos = [c for c in casos if c[2] != c[1] and c[2].strip()]
    assert casos

    en5 = en1 = 0
    fuera = []
    for pid, nom, consulta in casos:
        ids = [c["producto_id"] for c in buscar(consulta, k=5)["candidatos"]]
        en5 += pid in ids
        en1 += bool(ids) and ids[0] == pid
        if pid not in ids:
            fuera.append(f"{nom!r} <- {consulta!r}")
    r5, r1 = en5 / len(casos), en1 / len(casos)
    print(f"{nombre:<17} n={len(casos):>3}  recall@5={r5:.3f}  recall@1={r1:.3f}")

    u5, u1 = UMBRAL[nombre]
    assert r5 >= u5, f"recall@5={r5:.3f} < {u5}; fuera del top-5: {fuera}"
    assert r1 >= u1, f"recall@1={r1:.3f} < {u1}"
