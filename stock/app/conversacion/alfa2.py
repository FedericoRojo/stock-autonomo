"""alfa2.py — α2: el agente libre de α con el arnés de un agente real.

Etapa 7 del plan de búsqueda conversacional. En el piloto de la etapa 4, α
perdió 3 de 7 objetivos por el arnés y no por la búsqueda: desde el turno 2 no
tenía los resultados de sus búsquedas (A1) y contestaba de memoria, y con
`tool_choice="auto"` escribía la respuesta como texto suelto. α2 es el mismo
agente libre —las mismas dos herramientas, el mismo modelo, el mismo contrato y
los mismos controles— con lo que tiene un agente real, para ver si β le sigue
ganando. `alfa.py` no se toca.

Lo que cambia respecto de α (decidido el 14/10/2026):
  - **Historial A2.** `Alfa2` guarda la transcripción entera entre turnos:
    cada `buscar` con su resultado y cada `contestar` con `{"enviado": true}`
    (la API exige un resultado por llamada). De lo que le pasa `bucle()` toma
    sólo los mensajes nuevos del cliente: sus respuestas ya están como
    `contestar`.
  - **Compactación de los pedidos cerrados.** Cuando un `contestar` válido trae
    `responder` o `no_tenemos` para un pedido, se borran de la transcripción
    las llamadas a `buscar` de ese pedido con sus resultados. Los mensajes del
    cliente y los `contestar` no se borran nunca: el `contestar` ya resume el
    pedido. Lo compactado va en `estado` (`{"compactados": [{pedido,
    busquedas}]}`), no en `avisos`. El cierre depende de cómo numera el modelo:
    si numera mal, se borra otra búsqueda y tiene que volver a buscar.
  - **`tool_choice="required"`**, siempre una herramienta. Si el modelo escribe
    texto igual, Groq contesta `tool_use_failed` (`pedir_herramientas`, 7.2):
    es una falla del modelo, va a `avisos` con el texto fallido y se fuerza
    `contestar`, como cualquier otra falla.
  - **`buscar` en líneas** `id | nombre | stock`, con `AGOTADO` si el stock es
    0, en vez del JSON de α (~300 tokens por búsqueda contra ~400).
  - **El prompt** es el de α con 4 cambios, cada uno exigido por el arnés y
    ninguno sacado de una falla del piloto (`CAMBIOS_SISTEMA`).

Hereda de `Alfa` lo que define cómo se mide: la validación de las dos
herramientas y `_completar` (stock real, `disponible_falso`, `id_inventado`,
`ids_inventados`, `candidatos`). `vistos` se acumula y no se compacta: un id
que salió de una búsqueda ya borrada no cuenta como inventado.

Si un mismo mensaje del modelo trae más llamadas después de un `contestar`
válido, cada una recibe `{"error": "el turno ya terminó"}` sin ejecutarse,
para que la transcripción siga válida. No es una falla; un `buscar` así queda
en `avisos` para verlo en la revisión.

    alfa2 = Alfa2()                    # una instancia por conversación
    bucle(caso, alfa2, nombre_sistema="alfa2", corrida="alfa2-piloto")
"""

from __future__ import annotations

import copy
from collections import Counter

from ..base.entorno import DIR_DATOS  # noqa: I001

from .alfa import (FORZAR_CONTESTAR, HERRAMIENTAS, MAX_BUSQUEDAS, SISTEMA, AVISO_SIN_RESPUESTA,
                   Alfa, validar_buscar, validar_contestar)

__all__ = ["SISTEMA_ALFA2", "HERRAMIENTAS_ALFA2", "CAMBIOS_SISTEMA", "ACCIONES_QUE_CIERRAN",
           "Alfa2"]

DIR_CRUDO = DIR_DATOS / "alfa2" / "crudo"
ACCIONES_QUE_CIERRAN = ("responder", "no_tenemos")
ENVIADO = '{"enviado": true}'
TURNO_TERMINADO = {"error": "el turno ya terminó"}
SIN_BUSQUEDAS = {"error": "no quedan búsquedas en este turno: contestá"}

# (lo de α, lo de α2): cada cambio con el paso del plan que lo exige.
CAMBIOS_SISTEMA = [
    # [paso 4] `buscar` devuelve líneas, con AGOTADO
    ("""busca en el catálogo y devuelve hasta 10 productos \
con id, nombre y stock. Buscá""",
     """busca en el catálogo y devuelve hasta 10 productos, \
uno por línea: id | nombre | stock. Si no hay stock dice AGOTADO. Buscá"""),
    # [paso 3] `required`; [pasos 2a y 2b] el historial A2 y la compactación
    ("""acciones dice qué hiciste con cada pedido del que hablás.
""",
     """acciones dice qué hiciste con cada pedido del que hablás.

Respondé siempre llamando a una herramienta: el mensaje para el cliente va sólo \
en contestar.

Los resultados de tus búsquedas siguen en la conversación: usalos, y buscá de \
nuevo sólo si el cliente agregó algo que esos resultados no traen. Cuando \
respondés un pedido o decís que no lo tenemos, sus búsquedas se borran; si el \
cliente vuelve sobre ese pedido, buscalo de nuevo.
"""),
    # [paso 4] el stock llega como número o AGOTADO
    ("""Decí si está \
disponible (stock mayor que 0) o agotado en este momento (stock 0). Si está \
agotado""",
     """Decí si está \
disponible o, si dice AGOTADO, que está agotado en este momento. Si está \
agotado"""),
]


def _cambiar(texto: str, cambios: list[tuple[str, str]]) -> str:
    for viejo, nuevo in cambios:
        if texto.count(viejo) != 1:
            raise ValueError(f"el texto a cambiar no aparece una sola vez: {viejo[:40]!r}")
        texto = texto.replace(viejo, nuevo)
    return texto


SISTEMA_ALFA2 = _cambiar(SISTEMA, CAMBIOS_SISTEMA)

HERRAMIENTAS_ALFA2 = copy.deepcopy(HERRAMIENTAS)
HERRAMIENTAS_ALFA2[0]["function"]["description"] = (
    "Busca productos del catálogo para un pedido del cliente. Devuelve hasta 10, "
    "uno por línea: id | nombre | stock. Si no hay stock dice AGOTADO.")


def lineas(filas: list[dict]) -> str:
    """Lo que devuelve `Alfa._buscar` → el texto que lee el modelo."""
    if not filas:
        return "sin resultados"
    return "\n".join(f"{f['id']} | {f['nombre']} | {f['stock'] if f['stock'] > 0 else 'AGOTADO'}"
                     for f in filas)


class _AnotacionesDelTurno:
    """Lo que se mide en un turno: llamadas, latencia, tokens, búsquedas, avisos y
    fallas. Arma lo que devuelve `Alfa2.__call__`."""

    def __init__(self):
        self.llamadas_llm = 0
        self.latencia_s = 0.0
        self.uso = {"entrada": 0, "salida": 0}
        self.busquedas: list[dict] = []
        self.avisos: list[str] = []
        self.fallas = 0

    def anotar_llamada(self, sobre: dict) -> None:
        self.llamadas_llm += 1
        self.latencia_s += sobre.get("latencia_s") or 0
        for clase_de_tokens in self.uso:
            self.uso[clase_de_tokens] += (sobre.get("uso") or {}).get(clase_de_tokens) or 0

    def avisar(self, aviso: str) -> None:
        self.avisos.append(aviso)

    def anotar_falla(self, motivo: str) -> None:
        self.avisar(motivo)
        self.fallas += 1

    def sin_reintentos(self) -> bool:
        """Después de una falla se reintenta una sola vez, con `contestar` forzado."""
        return self.fallas > 1

    def sin_busquedas_disponibles(self) -> bool:
        return len(self.busquedas) >= MAX_BUSQUEDAS

    def respuesta(self, texto: str, acciones: list[dict], compactados=()) -> dict:
        respuesta = {"texto": texto, "acciones": acciones, "llamadas_llm": self.llamadas_llm,
                     "latencia_s": round(self.latencia_s, 2), "termina": False,
                     "busquedas": self.busquedas, "uso": self.uso, "avisos": self.avisos}
        if compactados:
            respuesta["estado"] = {"compactados": list(compactados)}
        return respuesta

    def respuesta_vacia(self) -> dict:
        return self.respuesta("", [])


class Alfa2(Alfa):
    """α con historial A2, compactación, `required` y `buscar` en líneas. Una
    instancia por conversación: la transcripción vive en `self.mensajes`."""

    def __init__(self, *, dir_crudo=DIR_CRUDO, **kw):
        super().__init__(dir_crudo=dir_crudo, **kw)
        self.mensajes: list[dict] = [{"role": "system", "content": SISTEMA_ALFA2}]
        self.n_historial = 0                  # entradas del historial de `bucle()` ya leídas
        self.pedido_de: dict[str, int] = {}   # id de llamada de cada `buscar` válido → pedido

    def firma(self, mensajes: list[dict], tool_choice) -> list:
        return [SISTEMA_ALFA2, HERRAMIENTAS_ALFA2, mensajes, tool_choice, self.max_tokens]

    def __call__(self, historial: list[dict]) -> dict:
        self._sumar_mensajes_nuevos_del_cliente(historial)
        anotaciones = _AnotacionesDelTurno()
        forzar_contestar = False
        while True:
            contestar_forzado = forzar_contestar or anotaciones.sin_busquedas_disponibles()
            sobre = self._pedir_al_modelo(contestar_forzado, anotaciones)
            if sobre.get("mensaje") is not None:
                contestado, fallo = self._atender_mensaje(sobre["mensaje"], contestar_forzado,
                                                          anotaciones)
            elif sobre.get("falla_modelo"):
                contestado, fallo = None, f"{sobre['falla_modelo']}: {sobre.get('texto_fallido')}"
            else:
                anotaciones.avisar(f"{AVISO_SIN_RESPUESTA}: {sobre.get('error')}")
                return anotaciones.respuesta_vacia()
            if contestado:
                return self._cerrar_turno(contestado, anotaciones)
            if fallo:
                anotaciones.anotar_falla(fallo)
                if anotaciones.sin_reintentos():
                    return anotaciones.respuesta_vacia()
                forzar_contestar = True

    def _sumar_mensajes_nuevos_del_cliente(self, historial: list[dict]) -> None:
        for entrada in historial[self.n_historial:]:
            if entrada["rol"] == "cliente":
                self.mensajes.append({"role": "user", "content": entrada["texto"]})
        self.n_historial = len(historial)

    def _pedir_al_modelo(self, contestar_forzado: bool,
                         anotaciones: _AnotacionesDelTurno) -> dict:
        tool_choice = FORZAR_CONTESTAR if contestar_forzado else "required"
        sobre = self.llamar_(self.mensajes, HERRAMIENTAS_ALFA2, tool_choice, self.modelo,
                             self.dir_crudo, self.firma(self.mensajes, tool_choice),
                             max_tokens=self.max_tokens)
        anotaciones.anotar_llamada(sobre)
        return sobre

    def _atender_mensaje(self, mensaje: dict, contestar_forzado: bool,
                         anotaciones: _AnotacionesDelTurno) -> tuple[dict | None, str | None]:
        """Un mensaje del modelo → `(contestado, fallo)`: los argumentos del
        `contestar` válido, o el motivo de la última falla."""
        llamadas = mensaje.get("tool_calls") or []
        self._agregar_a_la_transcripcion(mensaje.get("content"), llamadas)
        if not llamadas:
            return None, "texto sin llamar a una herramienta"
        return self._atender_llamadas(llamadas, contestar_forzado, anotaciones)

    def _agregar_a_la_transcripcion(self, contenido: str | None, llamadas: list[dict]) -> None:
        if not contenido and not llamadas:
            return
        mensaje = {"role": "assistant", "content": contenido}
        if llamadas:
            mensaje["tool_calls"] = [{"id": llamada["id"], "type": "function",
                                      "function": {"name": llamada["nombre"],
                                                   "arguments": llamada["argumentos"]}}
                                     for llamada in llamadas]
        self.mensajes.append(mensaje)

    def _atender_llamadas(self, llamadas: list[dict], contestar_forzado: bool,
                          anotaciones: _AnotacionesDelTurno) -> tuple[dict | None, str | None]:
        fallo = None
        for posicion, llamada in enumerate(llamadas):
            if llamada["nombre"] == "contestar":
                contestado, fallo_de_la_llamada = self._atender_contestar(llamada)
                if contestado:
                    self._descartar_llamadas_tras_contestar(llamadas[posicion + 1:], anotaciones)
                    return contestado, None
            elif llamada["nombre"] == "buscar":
                fallo_de_la_llamada = self._atender_buscar(llamada, contestar_forzado,
                                                           anotaciones)
            else:
                fallo_de_la_llamada = f"herramienta desconocida: {llamada['nombre']}"
                self._devolver(self.mensajes, llamada, {"error": fallo_de_la_llamada})
            fallo = fallo_de_la_llamada or fallo
        return None, fallo

    def _atender_contestar(self, llamada: dict) -> tuple[dict | None, str | None]:
        args, errores = validar_contestar(llamada["argumentos"])
        if errores:
            self._devolver(self.mensajes, llamada, {"error": errores})
            return None, f"contestar inválido: {'; '.join(errores)}"
        self._agregar_resultado(llamada, ENVIADO)
        return args, None

    def _descartar_llamadas_tras_contestar(self, resto: list[dict],
                                           anotaciones: _AnotacionesDelTurno) -> None:
        for llamada in resto:
            self._devolver(self.mensajes, llamada, TURNO_TERMINADO)
            if llamada["nombre"] == "buscar":
                anotaciones.avisar("buscar después de contestar: no se ejecutó")

    def _atender_buscar(self, llamada: dict, contestar_forzado: bool,
                        anotaciones: _AnotacionesDelTurno) -> str | None:
        if contestar_forzado or anotaciones.sin_busquedas_disponibles():
            # Igual que en α: pasarse del tope en un mismo mensaje no es
            # falla; buscar con `contestar` forzado, sí.
            self._devolver(self.mensajes, llamada, SIN_BUSQUEDAS)
            return "buscar con contestar forzado" if contestar_forzado else None
        args, errores = validar_buscar(llamada["argumentos"])
        if errores:
            self._devolver(self.mensajes, llamada, {"error": errores})
            return f"buscar inválido: {'; '.join(errores)}"
        filas = self._buscar(args, anotaciones.busquedas)
        self.pedido_de[llamada["id"]] = args["pedido"]
        self._agregar_resultado(llamada, lineas(filas))
        return None

    def _agregar_resultado(self, llamada: dict, contenido: str) -> None:
        """Como `_devolver`, pero con el texto tal cual, sin pasarlo a JSON."""
        self.mensajes.append({"role": "tool", "tool_call_id": llamada["id"],
                              "content": contenido})

    def _cerrar_turno(self, contestado: dict, anotaciones: _AnotacionesDelTurno) -> dict:
        acciones = self._completar(contestado["acciones"])
        return anotaciones.respuesta(contestado["texto"], acciones,
                                     self._compactar(contestado["acciones"]))

    def _compactar(self, acciones: list[dict]) -> list[dict]:
        """Borra de la transcripción las búsquedas de los pedidos que este
        `contestar` cerró → `[{pedido, busquedas}]`, lo borrado por pedido."""
        cerrados = {accion["pedido"] for accion in acciones
                    if accion["accion"] in ACCIONES_QUE_CIERRAN}
        borrar = {id_llamada for id_llamada, pedido in self.pedido_de.items()
                  if pedido in cerrados}
        if not borrar:
            return []
        cuenta = Counter(self.pedido_de.pop(id_llamada) for id_llamada in sorted(borrar))
        quedan = []
        for mensaje in self.mensajes:
            if mensaje["role"] == "tool" and mensaje["tool_call_id"] in borrar:
                continue
            if mensaje.get("tool_calls"):
                llamadas = [llamada for llamada in mensaje["tool_calls"]
                            if llamada["id"] not in borrar]
                if not llamadas and not mensaje.get("content"):
                    continue
                if len(llamadas) != len(mensaje["tool_calls"]):
                    mensaje = {clave: valor for clave, valor in mensaje.items()
                               if clave != "tool_calls"}
                    if llamadas:
                        mensaje["tool_calls"] = llamadas
            quedan.append(mensaje)
        self.mensajes[:] = quedan
        return [{"pedido": pedido, "busquedas": busquedas}
                for pedido, busquedas in sorted(cuenta.items())]
