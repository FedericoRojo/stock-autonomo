"""Tests de `app/enriquecer.py`. Corren sin red, sin SDK de Gemini y sin key.

Lo que se prueba es lo que no depende del modelo: que un lote desalineado no
le asigne a un renglón los atributos de otro, que lo que falta se pida de a
uno, que los repetidos se pidan una vez, y que importar el módulo no arrastre
`google.genai` — que es lo que lo mantiene independiente del resto de stock.
La llamada se reemplaza por un `pedir_lote` falso.
"""

import json
import subprocess
import sys

import pytest

from app import enriquecer as enr


def _crudo(*renglones: dict) -> str:
    return json.dumps({"renglones": list(renglones)}, ensure_ascii=False)


def _r(i, tipo="cosa", marca=None, color=None, unidad=None) -> dict:
    return {"id": i, "tipo": tipo, "marca": marca, "color": color, "unidad": unidad}


# ---------------------------------------------------------------------------
# validar_lote
# ---------------------------------------------------------------------------

def test_lote_completo():
    ok, faltan, avisos = enr.validar_lote([0, 1], _crudo(_r(0, "barniz"), _r(1, "papel")))
    assert faltan == [] and avisos == []
    assert ok[0]["tipo"] == "barniz" and ok[1]["tipo"] == "papel"


def test_id_no_pedido_se_descarta_y_el_ausente_falta():
    # Lo que pasó en la prueba de humo: pidió 0 y 1, devolvió 0 y 2.
    ok, faltan, avisos = enr.validar_lote([0, 1], _crudo(_r(0), _r(2)))
    assert list(ok) == [0]
    assert faltan == [1]
    assert any("2" in a for a in avisos)


def test_id_duplicado_no_se_adivina():
    ok, faltan, _ = enr.validar_lote([0, 1], _crudo(_r(0), _r(1, "a"), _r(1, "b")))
    assert list(ok) == [0] and faltan == [1]


def test_id_como_string():
    ok, faltan, _ = enr.validar_lote([3], _crudo({**_r(0), "id": "3"}))
    assert list(ok) == [3] and faltan == []


@pytest.mark.parametrize("crudo", [None, "", "no hay json", '{"otra": 1}', '{"renglones": 5}'])
def test_respuesta_rota_pierde_todo_el_lote(crudo):
    ok, faltan, avisos = enr.validar_lote([0, 1], crudo)
    assert ok == {} and faltan == [0, 1] and avisos


def test_ruido_alrededor_del_json():
    # Gemma dejó un ``` suelto después del JSON aun con response_schema.
    ok, faltan, _ = enr.validar_lote([0], _crudo(_r(0)) + " ```")
    assert list(ok) == [0] and faltan == []


# ---------------------------------------------------------------------------
# normalizar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("unidad, esperado", [
    ({"valor": "250", "unidad": "ML"}, {"valor": 250.0, "unidad": "ml"}),
    ({"valor": 40, "unidad": "GRS"}, {"valor": 40.0, "unidad": "g"}),
    ({"valor": "17,5", "unidad": "mts."}, {"valor": 17.5, "unidad": "m"}),
    ({"valor": 100, "unidad": "unidades"}, {"valor": 100.0, "unidad": "u"}),
    ({"valor": 45, "unidad": "cm"}, None),          # fuera de la tabla: ausente
    ({"valor": None, "unidad": "ml"}, None),
    ({"valor": "mucho", "unidad": "ml"}, None),
    (None, None),
])
def test_unidad(unidad, esperado):
    assert enr.normalizar(_r(0, unidad=unidad))["unidad"] == esperado


def test_nulos_y_minusculas():
    n = enr.normalizar(_r(0, tipo="  Papel  CREPE ", marca="LUMA", color="null"))
    assert n == {"tipo": "papel crepe", "marca": "LUMA", "color": None, "unidad": None}


def test_partir():
    assert enr.partir(list(range(7)), 3) == [[0, 1, 2], [3, 4, 5], [6]]
    assert enr.partir([], 10) == []
    with pytest.raises(ValueError):
        enr.partir([1], 0)


# ---------------------------------------------------------------------------
# enriquecer, con la llamada reemplazada
# ---------------------------------------------------------------------------

class Falso:
    """`pedir_lote` falso: contesta cada renglón con su descripción como tipo,
    salvo los ids de `desalinear`, que en un lote de más de uno vuelven con el
    id corrido."""

    def __init__(self, desalinear=()):
        self.desalinear = set(desalinear)
        self.lotes: list[list[int]] = []

    def __call__(self, renglones, modelo=None, refrescar=False):
        ids = [r["id"] for r in renglones]
        self.lotes.append(ids)
        salida = []
        for r in renglones:
            rid = r["id"] + 100 if len(renglones) > 1 and r["id"] in self.desalinear else r["id"]
            salida.append(_r(rid, tipo=r["descripcion"]))
        return {"crudo": _crudo(*salida), "latencia_s": 1.0, "cache": False,
                "tokens": {"entrada": 10, "salida": 5, "razonamiento": None}}


def test_orden_lotes_y_repetidos(monkeypatch):
    falso = Falso()
    monkeypatch.setattr(enr, "pedir_lote", falso)
    descs = ["A", "B", "a", None, "C", "D", "B"]
    res = enr.enriquecer(descs, lote=2)

    # "a" y "B" repetidos se piden una vez; None no se pide.
    assert falso.lotes == [[0, 1], [2, 3]]
    assert [r and r["tipo"] for r in res["renglones"]] == ["a", "b", "a", None, "c", "d", "b"]
    assert res["stats"]["llamadas"] == 2 and res["stats"]["reintentos_individuales"] == 0


def test_desalineado_se_pide_de_a_uno(monkeypatch):
    falso = Falso(desalinear={1})
    monkeypatch.setattr(enr, "pedir_lote", falso)
    res = enr.enriquecer(["A", "B", "C"], lote=3)

    assert falso.lotes == [[0, 1, 2], [1]]
    assert [r["tipo"] for r in res["renglones"]] == ["a", "b", "c"]
    assert res["stats"]["reintentos_individuales"] == 1
    assert any("101" in a for a in res["avisos"])


def test_lo_que_no_se_resuelve_queda_en_none(monkeypatch):
    monkeypatch.setattr(enr, "pedir_lote", lambda *a, **k: {"crudo": None, "error": "503"})
    res = enr.enriquecer(["A", "B"], lote=2)
    assert res["renglones"] == [None, None]
    assert sum("sin resolver" in a for a in res["avisos"]) == 2


# ---------------------------------------------------------------------------
# Independencia
# ---------------------------------------------------------------------------

def test_importar_no_carga_el_sdk():
    # En un proceso aparte: en este, otro test o plugin podría haberlo cargado.
    codigo = "import sys, app.enriquecer; sys.exit('google.genai' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", codigo]).returncode == 0
