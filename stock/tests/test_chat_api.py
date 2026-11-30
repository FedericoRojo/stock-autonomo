"""Tests de la etapa 6.2: los endpoints del chat. Sin red y sin base.

El `chat` de `app/main.py` se reemplaza por un `Chat` con β y registro falsos
(los de `test_chat.py`, armados acá de nuevo en chico), o por uno que tira el
error que se quiere ver. Lo que hace `Chat` se prueba en `test_chat.py`; acá,
sólo la traducción a HTTP.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main
from app.conversacion.chat import Chat, ContratoRoto, Ocupado

LISTA = {"texto": "Tengo estas opciones:\n1. A\n2. B\n¿Cuál querés?",
         "acciones": [{"pedido": 0, "accion": "listar", "opciones": [55, 56]}],
         "llamadas_llm": 2, "latencia_s": 1.5, "termina": False}


class RegistroFalso:
    def __init__(self):
        self.abiertas, self.cerradas, self.turnos = [], [], []

    def abrir(self, sistema, *, corrida=None, caso=None, origen="simulador", objetivos=None):
        self.abiertas.append({"sistema": sistema, "corrida": corrida, "caso": caso,
                              "origen": origen})
        return len(self.abiertas)

    def anotar(self, cid, rol, texto, *, detalle=None, llamadas_llm=0, latencia_s=None):
        self.turnos.append((cid, rol, texto))
        return len(self.turnos)

    def cerrar(self, cid):
        self.cerradas.append(cid)


class ChatQueFalla:
    def __init__(self, error):
        self.error = error

    def mensaje(self, texto):
        raise self.error

    def reset(self):
        raise self.error


@pytest.fixture
def cliente(monkeypatch):
    reg = RegistroFalso()
    monkeypatch.setattr(main, "chat", Chat(sistema_=lambda: (lambda h: LISTA), registro_=reg))
    return TestClient(main.app), reg


def test_mensaje_devuelve_la_respuesta_de_beta(cliente):
    c, reg = cliente
    r = c.post("/chat/mensaje", json={"texto": "  hola, tenés cartulina verde?  "})
    assert r.status_code == 200
    cuerpo = r.json()
    assert set(cuerpo) == {"texto", "termina", "latencia_s", "llamadas_llm", "conversacion_id"}
    assert (cuerpo["texto"], cuerpo["termina"], cuerpo["llamadas_llm"],
            cuerpo["conversacion_id"]) == (LISTA["texto"], False, 2, 1)
    assert reg.turnos[0] == (1, "cliente", "hola, tenés cartulina verde?")   # sin espacios
    assert reg.abiertas[0]["origen"] == "chat"


def test_reset_da_204_y_el_siguiente_abre_otra(cliente):
    c, reg = cliente
    c.post("/chat/mensaje", json={"texto": "cartulina verde"})
    r = c.post("/chat/reset")
    assert (r.status_code, r.content) == (204, b"")
    assert reg.cerradas == [1]
    assert c.post("/chat/mensaje", json={"texto": "tenés pilas?"}).json()["conversacion_id"] == 2


def test_reset_sin_conversacion(cliente):
    c, reg = cliente
    assert c.post("/chat/reset").status_code == 204
    assert reg.cerradas == []


@pytest.mark.parametrize("texto", ["", "   ", "x" * 1001])
def test_texto_vacio_o_largo_da_422(cliente, texto):
    c, reg = cliente
    assert c.post("/chat/mensaje", json={"texto": texto}).status_code == 422
    assert reg.turnos == []


def test_ocupado_da_409(monkeypatch):
    monkeypatch.setattr(main, "chat", ChatQueFalla(Ocupado("hay un mensaje en curso")))
    c = TestClient(main.app)
    for r in (c.post("/chat/mensaje", json={"texto": "hola"}), c.post("/chat/reset")):
        assert r.status_code == 409
        assert "en curso" in r.json()["detail"]


def test_contrato_roto_da_502(monkeypatch):
    monkeypatch.setattr(main, "chat", ChatQueFalla(ContratoRoto(["sin texto"])))
    r = TestClient(main.app).post("/chat/mensaje", json={"texto": "hola"})
    assert r.status_code == 502
    assert "sin texto" in r.json()["detail"]
