"""chat.py — el chat del celular: una conversación con β a la vez.

    chat = Chat()
    chat.mensaje("hola, tenés cartulina verde?")   # → {texto, termina, latencia_s, …}
    chat.mensaje("la verde pastel")                # la misma β, que tiene la lista
    chat.reset()                                   # la próxima conversación empieza de cero

Etapa 6.1 del plan de búsqueda conversacional. Es lo que hay detrás de los
endpoints del chat (6.2): un solo chat, para ver a β andando desde la app.

El estado
---------
`Beta` recuerda la conversación en su instancia (los pedidos abiertos, sus
candidatos, lo que le mostró al cliente). Cada mensaje de la app es un request
aparte, así que `Chat` guarda esa instancia entre uno y otro, con el historial
y el id de la conversación en el registro. Hay una sola: el server tiene un
`Chat` y atiende una conversación a la vez (decidido el 07/10/2026; varios en
paralelo sería un diccionario por id). Si el server se reinicia, la
conversación en curso se pierde y el mensaje siguiente empieza otra.

Un mensaje
----------
Sin conversación, la abre en el registro (`origen = 'chat'`) y crea la `Beta`.
Anota el turno del cliente, le pasa el historial a β, valida el contrato y
anota el turno del sistema con `detalle_sistema()`, igual que `bucle()`, más
`latencia_total_s`: lo que tardó β de punta a punta (LLM, embeddings y base),
mientras que `latencia_s` del turno es sólo la de las llamadas al LLM.

La conversación es lineal: cliente, sistema, cliente. Un mensaje (o un reset)
que llega mientras otro está en curso no espera: `Ocupado`. Dos mensajes a la
vez tocarían el mismo estado de β, y ni siquiera llegan en orden seguro. La
app no deja mandar otro hasta tener la respuesta; esto es la red de seguridad.

β es la que midió `beta-3`, salvo la redacción de preguntas y listas, que
desde el 22/10/2026 nombran el tipo del pedido; con `completar_uso=False`: el
chat no repite llamadas del caché sólo para medir tokens.

`reset()` cierra la conversación en el registro y descarta la `Beta`; no borra
nada de la base, que queda para medir (`simular.py --ver --origen chat`).

Qué sistema contesta (14/10/2026)
---------------------------------
β por defecto. Con `SISTEMA_CHAT=alfa2` en el `.env`, contesta α2 (etapa 7):
`sistema_del_chat()` da la fábrica y el nombre que queda en el registro
(`alfa2:<modelo>`), así sus conversaciones no se mezclan con las de β. `Chat`
no cambia: cualquier sistema que cumpla el contrato y recuerde su conversación
en la instancia sirve. Se lee al levantar el server; para cambiarlo, se
reinicia. Un valor que no es `beta` ni `alfa2` no deja arrancar.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable

from . import registro
from .alfa import MODELO_ALFA
from .alfa2 import Alfa2
from .beta import MODELO_BETA, Beta
from .simulacion import detalle_sistema, validar_respuesta

__all__ = ["Chat", "Ocupado", "ContratoRoto", "nueva_beta", "sistema_del_chat",
           "SISTEMAS_CHAT"]

SISTEMAS_CHAT = ("beta", "alfa2")


class Ocupado(Exception):
    """Llegó un mensaje o un reset con otro mensaje en curso."""


class ContratoRoto(Exception):
    """β devolvió algo que no cumple el contrato; el turno quedó anotado."""

    def __init__(self, errores: list[str]):
        super().__init__("; ".join(errores))
        self.errores = errores


def nueva_beta() -> Beta:
    return Beta(completar_uso=False)


def sistema_del_chat(nombre: str | None = None) -> tuple[Callable, str]:
    """`SISTEMA_CHAT` del `.env` (o `nombre`) → `(fábrica, nombre en el registro)`."""
    if nombre is None:
        nombre = os.environ.get("SISTEMA_CHAT", "")
    nombre = nombre.strip().lower() or "beta"
    if nombre == "beta":
        return nueva_beta, f"beta:{MODELO_BETA}"
    if nombre == "alfa2":
        return Alfa2, f"alfa2:{MODELO_ALFA}"
    raise ValueError(f"SISTEMA_CHAT tiene que ser uno de {SISTEMAS_CHAT}, no {nombre!r}")


class Chat:
    def __init__(self, *, sistema_=nueva_beta, nombre_sistema: str | None = None,
                 registro_=registro):
        self.sistema_ = sistema_
        self.nombre_sistema = nombre_sistema or f"beta:{MODELO_BETA}"
        self.registro_ = registro_
        self._lock = threading.Lock()
        self.conversacion_id: int | None = None
        self.sistema = None
        self.historial: list[dict] = []

    def _tomar(self) -> None:
        if not self._lock.acquire(blocking=False):
            raise Ocupado("hay un mensaje en curso: esperá la respuesta")

    def mensaje(self, texto: str) -> dict:
        """El mensaje del cliente → `{texto, termina, latencia_s, llamadas_llm,
        conversacion_id}`, con `latencia_s` de punta a punta."""
        self._tomar()
        try:
            if self.conversacion_id is None:
                self.conversacion_id = self.registro_.abrir(self.nombre_sistema,
                                                            origen="chat")
                self.sistema = self.sistema_()
                self.historial = []
            cid = self.conversacion_id
            self.historial.append({"rol": "cliente", "texto": texto})
            self.registro_.anotar(cid, "cliente", texto)

            inicio = time.perf_counter()
            r = self.sistema(list(self.historial))
            total = round(time.perf_counter() - inicio, 2)

            errores = validar_respuesta(r)
            texto_sistema, detalle = detalle_sistema(r, errores)
            detalle["latencia_total_s"] = total
            if errores:
                self.registro_.anotar(cid, "sistema", texto_sistema, detalle=detalle)
                raise ContratoRoto(errores)
            self.registro_.anotar(cid, "sistema", texto_sistema, detalle=detalle,
                                  llamadas_llm=r.get("llamadas_llm", 0),
                                  latencia_s=r.get("latencia_s"))
            self.historial.append({"rol": "sistema", "texto": texto_sistema})
            return {"texto": texto_sistema, "termina": bool(r.get("termina")),
                    "latencia_s": total, "llamadas_llm": r.get("llamadas_llm", 0),
                    "conversacion_id": cid}
        finally:
            self._lock.release()

    def reset(self) -> None:
        """Cierra la conversación en curso, si hay, y la próxima empieza de cero."""
        self._tomar()
        try:
            if self.conversacion_id is not None:
                self.registro_.cerrar(self.conversacion_id)
            self.conversacion_id, self.sistema, self.historial = None, None, []
        finally:
            self._lock.release()
