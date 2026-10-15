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
        mensajes = self.mensajes
        for t in historial[self.n_historial:]:
            if t["rol"] == "cliente":
                mensajes.append({"role": "user", "content": t["texto"]})
        self.n_historial = len(historial)

        llamadas, latencia, fallas = 0, 0.0, 0
        uso = {"entrada": 0, "salida": 0}
        busquedas: list[dict] = []
        avisos: list[str] = []

        def salida(texto: str, acciones: list[dict], compactados=()) -> dict:
            r = {"texto": texto, "acciones": acciones, "llamadas_llm": llamadas,
                 "latencia_s": round(latencia, 2), "termina": False,
                 "busquedas": busquedas, "uso": uso, "avisos": avisos}
            return r | {"estado": {"compactados": list(compactados)}} if compactados else r

        forzar = False
        while True:
            tool_choice = (FORZAR_CONTESTAR if forzar or len(busquedas) >= MAX_BUSQUEDAS
                           else "required")
            sobre = self.llamar_(mensajes, HERRAMIENTAS_ALFA2, tool_choice, self.modelo,
                                 self.dir_crudo, self.firma(mensajes, tool_choice),
                                 max_tokens=self.max_tokens)
            llamadas += 1
            latencia += sobre.get("latencia_s") or 0
            for k in uso:
                uso[k] += (sobre.get("uso") or {}).get(k) or 0
            m = sobre.get("mensaje")
            if m is None and sobre.get("falla_modelo"):
                avisos.append(f"{sobre['falla_modelo']}: {sobre.get('texto_fallido')}")
                fallas += 1
                if fallas > 1:
                    return salida("", [])
                forzar = True
                continue
            if m is None:
                avisos.append(f"{AVISO_SIN_RESPUESTA}: {sobre.get('error')}")
                return salida("", [])

            pedidas = m.get("tool_calls") or []
            if m.get("content") or pedidas:
                mensajes.append({"role": "assistant", "content": m.get("content"), **(
                    {"tool_calls": [{"id": c["id"], "type": "function",
                                     "function": {"name": c["nombre"],
                                                  "arguments": c["argumentos"]}}
                                    for c in pedidas]} if pedidas else {})})
            forzada = tool_choice != "required"
            fallo = None if pedidas else "texto sin llamar a una herramienta"
            for i, c in enumerate(pedidas):
                if c["nombre"] == "contestar":
                    args, errores = validar_contestar(c["argumentos"])
                    if not errores:
                        mensajes.append({"role": "tool", "tool_call_id": c["id"],
                                         "content": ENVIADO})
                        for resto in pedidas[i + 1:]:
                            self._devolver(mensajes, resto, TURNO_TERMINADO)
                            if resto["nombre"] == "buscar":
                                avisos.append("buscar después de contestar: no se ejecutó")
                        acciones = self._completar(args["acciones"])
                        return salida(args["texto"], acciones, self._compactar(args["acciones"]))
                    fallo = f"contestar inválido: {'; '.join(errores)}"
                    self._devolver(mensajes, c, {"error": errores})
                elif c["nombre"] == "buscar" and not forzada and len(busquedas) < MAX_BUSQUEDAS:
                    args, errores = validar_buscar(c["argumentos"])
                    if errores:
                        fallo = f"buscar inválido: {'; '.join(errores)}"
                        self._devolver(mensajes, c, {"error": errores})
                    else:
                        filas = self._buscar(args, busquedas)
                        self.pedido_de[c["id"]] = args["pedido"]
                        mensajes.append({"role": "tool", "tool_call_id": c["id"],
                                         "content": lineas(filas)})
                elif c["nombre"] == "buscar":
                    # Igual que en α: pasarse del tope en un mismo mensaje no es
                    # falla; buscar con `contestar` forzado, sí.
                    if forzada:
                        fallo = "buscar con contestar forzado"
                    self._devolver(mensajes, c, {"error": "no quedan búsquedas en este "
                                                          "turno: contestá"})
                else:
                    fallo = f"herramienta desconocida: {c['nombre']}"
                    self._devolver(mensajes, c, {"error": fallo})
            if fallo:
                avisos.append(fallo)
                fallas += 1
                if fallas > 1:
                    return salida("", [])
                forzar = True

    def _compactar(self, acciones: list[dict]) -> list[dict]:
        """Borra de la transcripción las búsquedas de los pedidos que este
        `contestar` cerró → `[{pedido, busquedas}]`, lo borrado por pedido."""
        cerrados = {a["pedido"] for a in acciones if a["accion"] in ACCIONES_QUE_CIERRAN}
        borrar = {i for i, p in self.pedido_de.items() if p in cerrados}
        if not borrar:
            return []
        cuenta = Counter(self.pedido_de.pop(i) for i in sorted(borrar))
        quedan = []
        for m in self.mensajes:
            if m["role"] == "tool" and m["tool_call_id"] in borrar:
                continue
            if m.get("tool_calls"):
                llamadas = [c for c in m["tool_calls"] if c["id"] not in borrar]
                if not llamadas and not m.get("content"):
                    continue
                if len(llamadas) != len(m["tool_calls"]):
                    m = {k: v for k, v in m.items() if k != "tool_calls"}
                    if llamadas:
                        m["tool_calls"] = llamadas
            quedan.append(m)
        self.mensajes[:] = quedan
        return [{"pedido": p, "busquedas": n} for p, n in sorted(cuenta.items())]
