"""Tests de la etapa 6.1: el chat del celular. Sin red y sin base.

`Chat` recibe una β falsa (respuestas armadas a mano) y un registro falso en
memoria, con la misma firma que `registro.py`. `detalle_sistema()` se prueba
aparte: es lo que hace que el chat anote igual que `bucle()`, cuyos tests
contra la base siguen en `test_simulacion.py`.
"""

from __future__ import annotations

import pytest

from app.conversacion.beta import MODELO_BETA
from app.conversacion.alfa import MODELO_ALFA
from app.conversacion.alfa2 import Alfa2
from app.conversacion.chat import Chat, ContratoRoto, Ocupado, nueva_beta, sistema_del_chat
from app.conversacion.simulacion import detalle_sistema


class RegistroFalso:
    def __init__(self):
        self.conversaciones: dict[int, dict] = {}

    def abrir(self, sistema, *, corrida=None, caso=None, origen="simulador", objetivos=None):
        cid = len(self.conversaciones) + 1
        self.conversaciones[cid] = {"sistema": sistema, "corrida": corrida, "caso": caso,
                                    "origen": origen, "objetivos": objetivos,
                                    "cerrada": False, "turnos": []}
        return cid

    def anotar(self, cid, rol, texto, *, detalle=None, llamadas_llm=0, latencia_s=None):
        turnos = self.conversaciones[cid]["turnos"]
        turnos.append({"n": len(turnos) + 1, "rol": rol, "texto": texto, "detalle": detalle,
                       "llamadas_llm": llamadas_llm, "latencia_s": latencia_s})
        return len(turnos)

    def cerrar(self, cid):
        self.conversaciones[cid]["cerrada"] = True


LISTA = {"texto": "Tengo estas opciones:\n1. A\n2. B\n¿Cuál querés?",
         "acciones": [{"pedido": 0, "accion": "listar", "opciones": [55, 56]}],
         "llamadas_llm": 2, "latencia_s": 1.5, "termina": False,
         "busquedas": [{"pedido": 0, "texto": "cartulina verde", "ids": [55, 56]}],
         "uso": {"entrada": 900, "salida": 40, "sin_uso": 0}, "avisos": [],
         "estado": {"pedidos": [], "llamadas": {}}}
RESPONDE = {"texto": "Tengo B, disponible.",
            "acciones": [{"pedido": 0, "accion": "responder", "producto_id": 56,
                          "disponible": True}],
            "llamadas_llm": 2, "latencia_s": 1.1, "termina": True}


class BetaFalsa:
    """Devuelve las respuestas en orden y guarda los historiales que recibió."""

    creadas: list[BetaFalsa] = []

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas) or [LISTA, RESPONDE]
        self.vistos: list[list[dict]] = []
        BetaFalsa.creadas.append(self)

    def __call__(self, historial):
        self.vistos.append(historial)
        return self.respuestas[min(len(self.vistos), len(self.respuestas)) - 1]


def _chat(*respuestas):
    BetaFalsa.creadas = []
    reg = RegistroFalso()
    return Chat(sistema_=lambda: BetaFalsa(*respuestas), registro_=reg), reg


# ---------------------------------------------------------------------------
# detalle_sistema
# ---------------------------------------------------------------------------

def test_detalle_sistema_respuesta_valida():
    texto, detalle = detalle_sistema(LISTA, [])
    assert texto == LISTA["texto"]
    assert detalle == {"acciones": LISTA["acciones"], "termina": False,
                       **{k: LISTA[k] for k in ("busquedas", "uso", "avisos", "estado")}}


def test_detalle_sistema_contrato_roto_guarda_errores_y_extras():
    assert detalle_sistema({"texto": "", "acciones": [], "avisos": ["x"]}, ["sin texto"]) == \
        ("(sin texto)", {"errores": ["sin texto"], "avisos": ["x"]})
    assert detalle_sistema(None, ["la respuesta no es un dict"]) == \
        ("(sin texto)", {"errores": ["la respuesta no es un dict"]})


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

def test_el_primer_mensaje_abre_la_conversacion_del_chat():
    chat, reg = _chat()
    r = chat.mensaje("hola, tenés cartulina verde?")
    conv = reg.conversaciones[r["conversacion_id"]]
    assert (conv["sistema"], conv["origen"]) == (f"beta:{MODELO_BETA}", "chat")
    assert (conv["corrida"], conv["caso"], conv["objetivos"]) == (None, None, None)
    assert len(BetaFalsa.creadas) == 1


def test_un_mensaje_anota_dos_turnos_como_bucle():
    chat, reg = _chat()
    r = chat.mensaje("hola, tenés cartulina verde?")
    assert (r["texto"], r["termina"], r["llamadas_llm"]) == (LISTA["texto"], False, 2)
    assert r["latencia_s"] >= 0
    cliente, sistema = reg.conversaciones[r["conversacion_id"]]["turnos"]
    assert (cliente["rol"], cliente["texto"], cliente["detalle"]) == \
        ("cliente", "hola, tenés cartulina verde?", None)
    assert (sistema["rol"], sistema["texto"]) == ("sistema", LISTA["texto"])
    assert (sistema["llamadas_llm"], sistema["latencia_s"]) == (2, 1.5)
    esperado = detalle_sistema(LISTA, [])[1]
    assert {k: v for k, v in sistema["detalle"].items() if k != "latencia_total_s"} == esperado
    assert sistema["detalle"]["latencia_total_s"] == r["latencia_s"]


def test_la_misma_beta_recibe_el_historial_que_crece():
    chat, reg = _chat()
    a = chat.mensaje("hola, tenés cartulina verde?")
    b = chat.mensaje("la verde pastel")
    assert a["conversacion_id"] == b["conversacion_id"]
    assert len(BetaFalsa.creadas) == 1
    vistos = BetaFalsa.creadas[0].vistos
    assert vistos[0] == [{"rol": "cliente", "texto": "hola, tenés cartulina verde?"}]
    assert vistos[1] == [{"rol": "cliente", "texto": "hola, tenés cartulina verde?"},
                         {"rol": "sistema", "texto": LISTA["texto"]},
                         {"rol": "cliente", "texto": "la verde pastel"}]
    assert b["termina"] is True
    assert [t["n"] for t in reg.conversaciones[a["conversacion_id"]]["turnos"]] == [1, 2, 3, 4]


def test_reset_cierra_y_el_siguiente_mensaje_abre_otra_con_beta_nueva():
    chat, reg = _chat()
    a = chat.mensaje("hola, tenés cartulina verde?")
    chat.reset()
    assert reg.conversaciones[a["conversacion_id"]]["cerrada"] is True
    assert chat.historial == []
    b = chat.mensaje("tenés pilas?")
    assert b["conversacion_id"] != a["conversacion_id"]
    assert len(BetaFalsa.creadas) == 2
    assert BetaFalsa.creadas[1].vistos[0] == [{"rol": "cliente", "texto": "tenés pilas?"}]
    assert reg.conversaciones[b["conversacion_id"]]["cerrada"] is False


def test_reset_sin_conversacion_no_hace_nada():
    chat, reg = _chat()
    chat.reset()
    assert reg.conversaciones == {}


def test_contrato_roto_queda_anotado_y_el_chat_sigue():
    roto = {"texto": "x", "acciones": [{"accion": "vender"}], "avisos": ["algo"]}
    chat, reg = _chat(roto, RESPONDE)
    with pytest.raises(ContratoRoto) as e:
        chat.mensaje("cartulina verde")
    assert e.value.errores
    cid = chat.conversacion_id
    turno = reg.conversaciones[cid]["turnos"][-1]
    assert turno["detalle"]["errores"] == e.value.errores
    assert turno["detalle"]["avisos"] == ["algo"]
    assert "latencia_total_s" in turno["detalle"]
    r = chat.mensaje("la verde pastel")
    assert (r["conversacion_id"], r["texto"]) == (cid, RESPONDE["texto"])


def test_mensaje_o_reset_con_otro_en_curso_da_ocupado():
    chat, reg = _chat()
    choques = []

    def beta_que_interrumpe(historial):
        for intento in (lambda: chat.mensaje("otro"), chat.reset):
            with pytest.raises(Ocupado):
                intento()
            choques.append(intento)
        return LISTA

    chat.sistema_ = lambda: beta_que_interrumpe
    r = chat.mensaje("cartulina verde")
    assert len(choques) == 2
    assert [t["rol"] for t in reg.conversaciones[r["conversacion_id"]]["turnos"]] == \
        ["cliente", "sistema"]
    chat.mensaje("la verde pastel")   # el lock quedó libre


def test_el_lock_se_libera_aunque_beta_falle():
    chat, _ = _chat()

    def beta_rota(historial):
        raise RuntimeError("se cayó la base")

    chat.sistema_ = lambda: beta_rota
    with pytest.raises(RuntimeError):
        chat.mensaje("cartulina verde")
    chat.reset()


def test_nueva_beta_no_completa_uso():
    assert nueva_beta().completar_uso is False


# ---------------------------------------------------------------------------
# qué sistema contesta: SISTEMA_CHAT (14/10/2026)
# ---------------------------------------------------------------------------

def test_sin_sistema_chat_contesta_beta(monkeypatch):
    monkeypatch.delenv("SISTEMA_CHAT", raising=False)
    assert sistema_del_chat() == (nueva_beta, f"beta:{MODELO_BETA}")
    monkeypatch.setenv("SISTEMA_CHAT", "")
    assert sistema_del_chat() == (nueva_beta, f"beta:{MODELO_BETA}")


def test_con_sistema_chat_alfa2_contesta_alfa2(monkeypatch):
    monkeypatch.setenv("SISTEMA_CHAT", " Alfa2 ")
    assert sistema_del_chat() == (Alfa2, f"alfa2:{MODELO_ALFA}")


def test_un_sistema_chat_desconocido_no_deja_arrancar():
    with pytest.raises(ValueError, match="alfa"):
        sistema_del_chat("gamma")


def test_alfa2_en_el_chat_recibe_cada_mensaje_una_vez():
    from tests.test_alfa import Guion, _accion, _buscar, _contestar, _llamada, _sobre, _stock

    guion = Guion(_sobre(_llamada("buscar", id_="b1", pedido=0, consulta="globo rojo")),
                  _sobre(_contestar(_accion(0, "listar", opciones=[1, 2]), id_="k1",
                                    texto="¿1. N°9 o 2. metalizado?")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=1, disponible=True),
                                    id_="k2", texto="El N°9 está disponible.")))
    reg = RegistroFalso()
    chat = Chat(sistema_=lambda: Alfa2(llamar_=guion, buscar_=_buscar, stock_=_stock,
                                       dir_crudo=None),
                nombre_sistema="alfa2:x", registro_=reg)
    chat.mensaje("tenés globos rojos?")
    assert chat.mensaje("el N°9")["texto"] == "El N°9 está disponible."
    assert reg.conversaciones[1]["sistema"] == "alfa2:x"
    usuario = [m["content"] for m in guion.vistas[2]["mensajes"] if m["role"] == "user"]
    assert usuario == ["tenés globos rojos?", "el N°9"]
