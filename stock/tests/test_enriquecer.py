"""Tests de `app/facturas/enriquecer.py`. Corren sin red y sin key.

Lo que se prueba es lo que no depende del modelo: que un lote desalineado no
le asigne a un renglón los atributos de otro, que lo que falta se pida de a
uno, que los repetidos se pidan una vez, y que importar el módulo no arrastre
`openai` — que es lo que lo mantiene independiente del resto de stock.
La llamada se reemplaza por un `pedir_lote` o un `_llamar` falsos.
"""

import json
import subprocess
import sys

import pytest

from app.facturas import enriquecer as enr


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
# Mensajes y reintentos, con la llamada reemplazada
# ---------------------------------------------------------------------------

def test_mensajes():
    m = enr._mensajes([{"id": 0, "descripcion": "X"}])
    assert [x["role"] for x in m] == ["system", "user", "assistant", "user"]
    assert m[0]["content"] == enr.SISTEMA
    assert json.loads(m[-1]["content"]) == [{"id": 0, "descripcion": "X"}]


@pytest.fixture
def sin_esperas(monkeypatch, tmp_path):
    monkeypatch.setattr(enr, "DIR_CRUDO", tmp_path)
    monkeypatch.setattr(enr.time, "sleep", lambda s: None)


def _fallando(monkeypatch, codigos):
    """`_llamar` que falla con cada código de `codigos` y después contesta."""
    llamadas = []

    def llamar(renglones, modelo):
        llamadas.append(1)
        if len(llamadas) <= len(codigos):
            raise enr._FalloAPI(codigos[len(llamadas) - 1], "falla")
        return _crudo(_r(0)), {"entrada": 1, "salida": 1, "razonamiento": None}

    monkeypatch.setattr(enr, "_llamar", llamar)
    return llamadas


def test_reintenta_5xx_y_timeout(monkeypatch, sin_esperas):
    llamadas = _fallando(monkeypatch, [503, None])
    sobre = enr.pedir_lote([{"id": 0, "descripcion": "X"}], enr.MODELO_ENRIQUECER)
    assert len(llamadas) == 3 and sobre["intentos"] == 3 and sobre["crudo"]
    # Queda en el caché: la segunda vez no llama.
    assert enr.pedir_lote([{"id": 0, "descripcion": "X"}], enr.MODELO_ENRIQUECER)["cache"]
    assert len(llamadas) == 3


def test_no_reintenta_4xx(monkeypatch, sin_esperas):
    llamadas = _fallando(monkeypatch, [400])
    sobre = enr.pedir_lote([{"id": 0, "descripcion": "X"}], enr.MODELO_ENRIQUECER)
    assert len(llamadas) == 1 and sobre["crudo"] is None and sobre["error"].startswith("400")


# ---------------------------------------------------------------------------
# En el flujo: el archivo, la propuesta y el aviso
# ---------------------------------------------------------------------------

@pytest.fixture
def en_tmp(monkeypatch, tmp_path):
    """`data/enriquecido/` en `tmp_path` y una factura de dos renglones."""
    monkeypatch.setattr(enr, "DIR_ENRIQUECIDO", tmp_path)
    doc = {"items": [{"descripcion": "CINTA PACKERS X 50 MTS"},
                     {"descripcion": "FLETE"}]}
    monkeypatch.setattr(enr, "leer_extraccion", lambda _id: {"doc": doc})
    return tmp_path


def test_la_factura_guarda_resuelto_por_renglon(monkeypatch, en_tmp):
    attrs = {"tipo": "cinta", "marca": "PACKERS", "color": None,
             "unidad": {"valor": 50.0, "unidad": "m"}}
    monkeypatch.setattr(enr, "enriquecer", lambda *a, **k: {
        "renglones": [attrs, None], "avisos": [], "stats": {}})

    enr.enriquecer_factura("t-1")
    renglones = enr.leer_enriquecido("t-1")["renglones"]

    assert [r["resuelto"] for r in renglones] == [True, False]
    assert enr.a_atributos(renglones[0]) == {
        "tipo": "cinta", "marca": "PACKERS", "color": None,
        "contenido": {"valor": 50.0, "unidad": "m"}}
    # Sin resolver no es "todo null": es que no hay propuesta.
    assert enr.a_atributos(renglones[1]) is None
    assert enr.avisos_atributos("t-1") == [
        "No logramos generar los atributos de 1 renglón: completalos a mano "
        "al confirmar si son productos nuevos."]


def test_sin_archivo_el_aviso_es_de_la_factura(en_tmp):
    # Lo que ve el usuario cuando `enriquecer_factura` lanzó en el POST.
    assert enr.leer_enriquecido("t-2") is None
    (aviso,) = enr.avisos_atributos("t-2")
    assert aviso.startswith("No logramos generar los atributos de esta factura")


def test_todo_resuelto_no_avisa(monkeypatch, en_tmp):
    monkeypatch.setattr(enr, "enriquecer", lambda *a, **k: {
        "renglones": [{"tipo": "cinta", "marca": None, "color": None, "unidad": None},
                      {"tipo": "flete", "marca": None, "color": None, "unidad": None}],
        "avisos": [], "stats": {}})
    enr.enriquecer_factura("t-3")
    assert enr.avisos_atributos("t-3") == []


def test_contenido_invalido_no_llega_a_la_api():
    r = {"resuelto": True, "tipo": "x", "marca": None, "color": None,
         "unidad": {"valor": 0, "unidad": "u"}}
    assert enr.a_atributos(r)["contenido"] is None


def test_la_api_valida_la_unidad_contra_la_lista_del_prompt():
    from pydantic import ValidationError

    from app.esquemas import Atributos

    ok = Atributos(contenido={"valor": 250, "unidad": "g"})
    assert ok.contenido.unidad == "g"
    with pytest.raises(ValidationError):
        Atributos(contenido={"valor": 250, "unidad": "grs"})
    with pytest.raises(ValidationError):
        Atributos(contenido={"valor": 0, "unidad": "g"})


# ---------------------------------------------------------------------------
# sugerir_factor: sólo lo que cuenta cosas, entero y mayor a 1
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("contenido, esperado", [
    ({"valor": 100.0, "unidad": "u"}, 100),        # FOLIO X 100 UND
    ({"valor": 20.0, "unidad": "hojas"}, 20),      # PAPEL FOTO X 20 HJ
    ({"valor": 48, "unidad": "hojas"}, 48),        # el cuaderno también: se sugiere, no se aplica
    ({"valor": 250.0, "unidad": "g"}, None),       # describe el envase, no cuenta envases
    ({"valor": 50.0, "unidad": "m"}, None),
    ({"valor": 12.5, "unidad": "u"}, None),        # el factor es entero
    ({"valor": 1.0, "unidad": "u"}, None),         # ×1 no es una sugerencia
    (None, None),
])
def test_sugerir_factor(contenido, esperado):
    assert enr.sugerir_factor({"tipo": "x", "contenido": contenido}) == esperado


def test_sin_propuesta_no_hay_sugerencia():
    assert enr.sugerir_factor(None) is None


# ---------------------------------------------------------------------------
# Independencia
# ---------------------------------------------------------------------------

def test_importar_no_carga_el_sdk():
    # En un proceso aparte: en este, otro test o plugin podría haberlo cargado.
    codigo = "import sys, app.facturas.enriquecer; sys.exit('openai' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", codigo]).returncode == 0
