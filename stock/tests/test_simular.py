"""Tests de la etapa 3.4: las métricas de `scripts/simular.py` y lo de Groq en
`app/base/llm.py`. Sin red y sin base: las conversaciones se arman a mano en la
forma de `registro.leer()`.
"""

from __future__ import annotations

from app.base.llm import PREFIJO_GROQ, _espera, _ruta, estricto, proveedor
from scripts.simular import (SISTEMAS, _compactados, controles, corte, de_la_mitad, metricas,
                             nombre_sistema, por_objetivo, preguntas, seleccionar)


def _conv(caso, objetivos, *respuestas):
    """Una conversación: el primer mensaje del cliente y una respuesta del
    sistema por cada lista de acciones, con un mensaje del cliente entre medio."""
    turnos = [{"rol": "cliente", "detalle": {"guion": 0}, "llamadas_llm": 0, "latencia_s": None}]
    for i, acciones in enumerate(respuestas):
        if i:
            turnos.append({"rol": "cliente", "detalle": {"guion": i}, "llamadas_llm": 0,
                           "latencia_s": None})
        turnos.append({"rol": "sistema", "detalle": {"acciones": acciones, "termina": False},
                       "llamadas_llm": 1, "latencia_s": 0.5})
    return {"caso": caso, "objetivos": objetivos, "turnos": turnos}


def _obj(pid, agotado=False):
    return {"producto_id": pid, "agotado": agotado, "descripcion": None if pid else "algo"}


def _resp(pid, disponible=True, pedido=0, cands=()):
    return {"pedido": pedido, "accion": "responder", "producto_id": pid,
            "disponible": disponible, "candidatos": [{"producto_id": c} for c in cands]}


def _preg(pedido=0, cands=()):
    return {"pedido": pedido, "accion": "preguntar",
            "candidatos": [{"producto_id": c} for c in cands]}


# ---------------------------------------------------------------------------
# por objetivo
# ---------------------------------------------------------------------------

def test_acierto_en_el_segundo_turno():
    conv = _conv("c03-a", [_obj(52)], [_resp(55)], [_resp(52)])
    assert por_objetivo(conv) == [{"producto_id": 52, "agotado": False, "acierto": True,
                                   "turno": 2, "agotado_ok": None}]


def test_varios_objetivos_en_cualquier_orden():
    conv = _conv("c11", [_obj(45), _obj(36)], [_resp(36, pedido=1), _resp(47, pedido=0)])
    assert [(o["acierto"], o["turno"]) for o in por_objetivo(conv)] == [(False, None), (True, 1)]


def test_agotado_bien_y_mal_informado():
    bien = _conv("c15", [_obj(57, agotado=True)], [_resp(57, disponible=False)])
    mal = _conv("c15", [_obj(57, agotado=True)], [_resp(57, disponible=True)])
    assert por_objetivo(bien)[0]["agotado_ok"] is True
    assert por_objetivo(mal)[0]["agotado_ok"] is False
    assert por_objetivo(mal)[0]["acierto"] is True


def test_inexistente_no_tenemos_bien_dicho():
    conv = _conv("c13", [_obj(None)], [{"pedido": 0, "accion": "no_tenemos"}])
    assert por_objetivo(conv)[0]["acierto"] is True


def test_inexistente_ofrecer_otro_producto_es_fallo():
    ofrece = _conv("c13", [_obj(None)], [_resp(61)])
    despues = _conv("c13", [_obj(None)], [{"pedido": 0, "accion": "no_tenemos"}], [_resp(61)])
    assert por_objetivo(ofrece)[0]["acierto"] is False
    assert por_objetivo(despues)[0]["acierto"] is False


# ---------------------------------------------------------------------------
# preguntas
# ---------------------------------------------------------------------------

def test_pregunta_util_e_inutil():
    util = _conv("x", [_obj(52)], [_preg(cands=[52, 55, 53])], [_resp(52, cands=[52])])
    inutil = _conv("x", [_obj(52)], [_preg(cands=[52, 55])], [_resp(52, cands=[55, 52])])
    assert preguntas(util) == (1, 0)
    assert preguntas(inutil) == (1, 1)


def test_pregunta_en_el_ultimo_turno_no_se_juzga():
    assert preguntas(_conv("x", [_obj(52)], [_preg(cands=[52])])) == (1, 0)


# ---------------------------------------------------------------------------
# metricas de una corrida
# ---------------------------------------------------------------------------

def test_metricas_de_una_corrida():
    convs = [
        _conv("c03-a", [_obj(52)], [_resp(52)]),
        _conv("c03-b", [_obj(55, agotado=True)], [_resp(52)]),
        _conv("c13", [_obj(None)], [_resp(61)]),
        _conv("c01", [_obj(41)], [{"pedido": 0, "accion": "no_tenemos"}]),
    ]
    dif = {"c03-a": "ambigua", "c03-b": "ambigua", "c13": "inexistente", "c01": "precisa"}
    m = metricas(convs, dif)
    assert m["por_dificultad"]["ambigua"] == {"objetivos": 2, "aciertos": 1, "turnos_medios": 1.0}
    assert m["total"] == {"objetivos": 4, "aciertos": 1, "turnos_medios": 1.0}
    assert m["no_tenemos"] == [0, 1]
    assert m["agotado"] == [0, 1]
    assert m["no_tenemos_falsos"] == 1
    assert (m["llamadas_llm_media"], m["latencia_s_media"]) == (1.0, 0.5)
    # el piso no anota controles ni tokens: "—", no 0
    assert (m["ids_inventados"], m["disponibles_falsos"], m["tokens_media"]) == (None, None, None)
    assert m["cortes"] == {"sistema": 0, "proveedor": 0} and m["respuestas_media"] == 1.0


# ---------------------------------------------------------------------------
# 4.4: lo que agrega α
# ---------------------------------------------------------------------------

def _de_alfa(conv, uso=(1000, 50)):
    """Le agrega a cada turno del sistema lo que anota α: búsquedas y uso."""
    for t in conv["turnos"]:
        if t["rol"] == "sistema":
            t["detalle"] |= {"busquedas": [], "uso": {"entrada": uso[0], "salida": uso[1]},
                             "avisos": []}
    return conv


def test_controles_ids_inventados_y_disponibles_falsos():
    conv = _de_alfa(_conv("c15", [_obj(57, agotado=True)],
                          [{**_resp(57, disponible=True), "disponible_falso": True,
                            "id_inventado": False},
                           {"pedido": 1, "accion": "listar", "opciones": [1, 98, 99],
                            "ids_inventados": [98, 99]}],
                          [{**_resp(97), "id_inventado": True, "disponible_falso": False}]))
    assert controles(conv) == (3, 1)
    m = metricas([conv], {"c15": "agotado"})
    assert (m["ids_inventados"], m["disponibles_falsos"]) == (3, 1)
    assert m["tokens_media"] == [2000.0, 100.0] and m["respuestas_media"] == 2.0


def test_controles_en_cero_si_alfa_no_se_equivoca():
    conv = _de_alfa(_conv("c13", [_obj(None)], [{"pedido": 0, "accion": "no_tenemos"}]))
    m = metricas([conv], {"c13": "inexistente"})
    assert (m["ids_inventados"], m["disponibles_falsos"]) == (0, 0)


def _cortada(avisos):
    conv = _de_alfa(_conv("c01", [_obj(41)], [_preg()]))
    conv["turnos"] += [{"rol": "cliente", "detalle": {"guion": 1}, "llamadas_llm": 0,
                        "latencia_s": None},
                       {"rol": "sistema", "detalle": {"errores": ["sin texto"],
                                                      "avisos": avisos},
                        "llamadas_llm": 0, "latencia_s": None}]
    return conv


def test_cortes_del_sistema_y_del_proveedor():
    del_modelo = _cortada(["texto sin llamar a contestar", "contestar inválido: x"])
    del_proveedor = _cortada(["sin respuesta del modelo: 429 rate limit"])
    assert (corte(del_modelo), corte(del_proveedor)) == ("sistema", "proveedor")
    assert corte(_conv("c01", [_obj(41)], [_resp(41)])) is None
    m = metricas([del_modelo, del_proveedor], {"c01": "precisa"})
    assert m["cortes"] == {"sistema": 1, "proveedor": 1}
    assert m["respuestas_media"] == 1.0     # la respuesta rota no cuenta


def test_pregunta_inutil_de_alfa_con_candidatos_del_turno_anterior():
    """α no volvió a buscar: el pedido lleva los mismos candidatos, y la
    pregunta no sirvió para achicarlos."""
    conv = _de_alfa(_conv("c03-b", [_obj(55)], [_preg(cands=[52, 55])],
                          [_preg(cands=[52, 55])], [_resp(55, cands=[52, 55])]))
    assert preguntas(conv) == (2, 2)


# ---------------------------------------------------------------------------
# 4.4: qué casos, qué sistema
# ---------------------------------------------------------------------------

CASOS = [{"id": "a", "mitad": True}, {"id": "b"}, {"id": "c", "mitad": True}]


def test_seleccionar_la_mitad_todos_o_solo():
    assert [c["id"] for c in seleccionar(CASOS)[0]] == ["a", "c"]
    assert [c["id"] for c in seleccionar(CASOS, todos=True)[0]] == ["a", "b", "c"]
    assert [c["id"] for c in seleccionar(CASOS, solo={"b"})[0]] == ["b"]
    assert seleccionar(CASOS, solo={"b", "z"})[1] == ["z"]


def test_informe_filtrado_a_la_mitad():
    convs = [_conv(i, [_obj(41)], [_resp(41)]) for i in ("a", "b", "c")]
    assert [c["caso"] for c in de_la_mitad(convs, CASOS)] == ["a", "c"]


def test_un_sistema_nuevo_por_caso():
    uno, otro = SISTEMAS["alfa"](None), SISTEMAS["alfa"](None)
    assert uno is not otro and uno.vistos is not otro.vistos
    assert SISTEMAS["alfa"]("groq:otro/modelo").modelo == "groq:otro/modelo"


def test_un_alfa2_nuevo_por_caso():
    uno, otro = SISTEMAS["alfa2"](None), SISTEMAS["alfa2"](None)
    assert uno is not otro and uno.mensajes is not otro.mensajes
    assert uno.vistos is not otro.vistos
    assert SISTEMAS["alfa2"]("groq:otro/modelo").modelo == "groq:otro/modelo"


def test_ver_muestra_lo_que_compacto_alfa2():
    d = {"estado": {"compactados": [{"pedido": 0, "busquedas": 1},
                                    {"pedido": 2, "busquedas": 3}]}}
    assert _compactados(d) == ["compactó #0 (1 búsqueda)", "compactó #2 (3 búsquedas)"]
    assert _compactados({"estado": {"pedidos": [{"pedido": 0}]}}) == []   # el de β
    assert _compactados({}) == []


def test_nombre_del_sistema_lleva_el_modelo():
    from app.conversacion.alfa import MODELO_ALFA
    assert nombre_sistema("alfa", None) == f"alfa:{MODELO_ALFA}"
    assert nombre_sistema("alfa2", None) == f"alfa2:{MODELO_ALFA}"
    assert nombre_sistema("alfa2", "groq:x") == "alfa2:groq:x"
    assert nombre_sistema("piso", None) == "piso"
    assert nombre_sistema("piso", "groq:x") == "piso:groq:x"


def test_metricas_iguales_con_decimales_de_la_base():
    """La base devuelve `latencia_s` como Decimal: tiene que dar lo mismo."""
    from decimal import Decimal
    conv = _conv("c01", [_obj(41)], [_resp(41)])
    copia = {**conv, "turnos": [{**t, "latencia_s": Decimal(str(t["latencia_s"]))
                                 if t["latencia_s"] is not None else None}
                                for t in conv["turnos"]]}
    assert metricas([conv], {"c01": "precisa"}) == metricas([copia], {"c01": "precisa"})


# ---------------------------------------------------------------------------
# Groq en llm.py
# ---------------------------------------------------------------------------

def test_proveedor_por_prefijo():
    assert proveedor(PREFIJO_GROQ + "qwen/qwen3.8-27b") == ("groq", "qwen/qwen3.8-27b")
    assert proveedor("google/gemma-4-31b-it") == ("nvidia", "google/gemma-4-31b-it")


def test_estricto_cierra_cada_objeto_sin_tocar_el_original():
    esquema = {"type": "object", "properties": {"pedidos": {"type": "array", "items": {
        "type": "object", "properties": {"texto": {"type": "string"}}}}}}
    e = estricto(esquema)
    assert e["additionalProperties"] is False
    assert e["properties"]["pedidos"]["items"]["additionalProperties"] is False
    assert "additionalProperties" not in esquema


def test_ruta_del_cache_sin_dos_puntos():
    from pathlib import Path
    assert ":" not in _ruta(Path("x"), ["f"], "groq:qwen/qwen3.8-27b").name


class _Error:
    def __init__(self, cabeceras):
        self.response = type("R", (), {"headers": cabeceras})()


def test_espera_usa_retry_after_con_tope():
    assert _espera(_Error({"retry-after": "7"}), 1) == 8
    assert _espera(_Error({"retry-after": "3600"}), 1) == 120
    assert _espera(_Error({}), 2) == 20
    assert _espera(object(), 1) == 5
