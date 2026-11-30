"""beta.py — β: un pipeline con estado por pedido, donde el código decide.

Etapa 5.4 del plan de búsqueda conversacional. Es la propuesta de la tesis,
contra α (un agente que decide todo) y el piso. El LLM sólo interpreta
lenguaje —qué dice el cliente, qué candidatos encajan, en qué difieren— y la
acción la elige el código, con el estado de cada pedido a la vista. Por
construcción no puede dar un id que no salió de una búsqueda ni una
disponibilidad que no salió del stock.

    beta = Beta()                      # MODELO_BETA: Qwen 3.8 27B por Groq
    bucle(caso, beta, nombre_sistema="beta:…", corrida="beta-1")

Una instancia por conversación; cumple el contrato de `simulacion.py`.

El estado, por pedido (`Pedido`)
--------------------------------
Un `id` que no cambia en toda la conversación (0, 1, 2…: la métrica de
preguntas inútiles compara un pedido entre turnos), sus textos —acumulados con
`unir()`—, los slots, los candidatos que dejó el último filtro, lo último que
se le mostró al cliente (`le_dijiste`) y la acción que lo produjo, las facetas
ya preguntadas y si está cerrado.

Un turno
--------
`__call__` es la lista de etapas, en orden; cada una es un método:

1. `_repartir_mensaje_entre_pedidos`. Sin pedidos abiertos,
   `interpretar(mensaje)` —la llamada del piso, con su caché—; con abiertos,
   `interpretar(mensaje, abiertos=…)` (5.3): cada parte va a su pedido o abre
   uno nuevo.
2. `_actualizar_candidatos_del_pedido`, por cada pedido que recibió algo, con
   su texto acumulado (5.2): filtra sus candidatos guardados; si no tiene, o
   no encaja ninguno, `buscar_pedido` (top-10, la misma búsqueda que el piso y
   α) y el filtro sobre esos.
3. `_separar_pedidos_que_reciben_accion`: la acción sale de la cantidad de
   candidatos, y la regla vive sólo en `decidir_accion_por_cantidad()`: 0 →
   `no_tenemos`; 1 → `responder`; 2 a 4 → `listar`; 5 o más → `preguntar`.
4. `_cerrar_pedidos_con_cero_o_un_candidato`: `no_tenemos` o `responder`, con
   `disponible = stock > 0`, y el pedido se cierra.
5. `_atender_al_primero_y_postergar_al_resto`. Una pregunta por mensaje: de
   los que necesitan pregunta o lista, sólo el de id más bajo; los demás
   esperan sin acción y la reciben en un turno siguiente, aunque el cliente no
   los nombre. Se pregunta por la faceta de `elegir_faceta_que_mas_separa()`
   (menor `separacion()` entre las no preguntadas, 5.1); sin faceta que separe,
   se listan los 4 primeros.
6. `_repetir_lo_pendiente_del_primer_abierto`, si no salió nada.
7. `_armar_respuesta_del_turno`.
El texto, por plantilla (`redactar_*`), sin LLM. Desde el 22/10/2026, después
de `beta-3`, la pregunta y la lista nombran el `tipo` del pedido si lo tiene
("¿Qué color de cartulina buscás?"), para que no se confunda con la respuesta
a otro pedido del mismo mensaje. Las acciones se arman en
`_armar_accion_*`, que no cambian el estado: lo cambian las etapas.
`termina` cuando todos los pedidos están cerrados.

Bordes (decididos al explicar 5.4, 06/10/2026):
  - `interpretar` sin respuesta: sin abiertos, el mensaje entero es un pedido
    (como el piso); con abiertos, va al pedido con la pregunta o lista
    pendiente.
  - `filtrar` sin respuesta: se queda con los candidatos que tenía, o con el
    top-10 si es una búsqueda nueva.
  - Un mensaje sin nada nuevo ("gracias") con pedidos abiertos: se repite lo
    pendiente del primero.

Lo que anota
------------
Cada acción lleva `pedido`, `texto`, `slots` y `candidatos` (los que encajan);
`responder`, `producto_id`, `disponible` y `stock`; `listar`, `opciones`;
`preguntar`, `faceta` y `valores`. Y los controles de α —`id_inventado`,
`ids_inventados`, `disponible_falso`, con `busquedas` en la respuesta—, para
que el informe los muestre: tienen que dar 0, y si no, es un error de código.
`estado` lleva cada pedido después del turno y las llamadas por clase.

`llamadas_llm` cuenta interpretar, filtrar y facetas, también las del caché
(lo que costaría en uso real, como el piso y α); `latencia_s` suma la de esas
llamadas; `uso`, sus tokens. Con `completar_uso` (por defecto) una respuesta
del caché sin tokens se repite sólo para medirlos (ver `pedir_json`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from ..base.db import transaccion
from .buscar_cliente import buscar_pedido
from .facetas import facetas, separacion
from .filtrar import filtrar, unir
from .interpretar import interpretar
from .simulacion import _stock, nombre_visible

__all__ = ["MODELO_BETA", "K_BETA", "MAX_LISTA", "Beta", "Pedido", "RespuestaAlPedido",
           "decidir_accion_por_cantidad", "elegir_faceta_que_mas_separa",
           "redactar_respuesta_con_disponibilidad", "redactar_no_tenemos",
           "redactar_lista_de_opciones", "redactar_pregunta_por_faceta"]

MODELO_BETA = os.environ.get("MODELO_BETA", "groq:qwen/qwen3.8-27b")
K_BETA = 10     # el top-k de la búsqueda, como el piso y α
MAX_LISTA = 4   # de 2 a 4 se lista; con más se pregunta
SLOTS = ("tipo", "marca", "color")
CLASES = ("interpretar", "filtrar", "facetas")
ACCIONES_QUE_CIERRAN = ("no_tenemos", "responder")

_CONSULTA_PRODUCTOS_POR_ID = (
    "SELECT id AS producto_id, nombre, tipo, marca, color, contenido_valor, "
    "contenido_unidad FROM producto WHERE id = ANY(%s)")


def _leer_productos_para_facetas(ids: list[int], conexion=None) -> dict[int, dict]:
    """Las filas de `producto` que mira `facetas()`, por id."""
    with transaccion(conexion) as conexion_abierta:
        filas = conexion_abierta.execute(_CONSULTA_PRODUCTOS_POR_ID, (ids,)).fetchall()
        return {fila["producto_id"]: dict(fila) for fila in filas}


# ---------------------------------------------------------------------------
# Plantillas
# ---------------------------------------------------------------------------

def redactar_respuesta_con_disponibilidad(nombre: str, disponible: bool) -> str:
    nombre_sin_codigo = nombre_visible(nombre)
    return (f"Tengo {nombre_sin_codigo}, disponible." if disponible
            else f"Tengo {nombre_sin_codigo}, pero está agotado en este momento.")


def redactar_no_tenemos(texto: str) -> str:
    return f"No tenemos {texto}."


def redactar_lista_de_opciones(nombres: list[str], tipo: str | None = None) -> str:
    filas = "\n".join(f"{numero}. {nombre_visible(nombre)}"
                      for numero, nombre in enumerate(nombres, 1))
    de_que = f" de {tipo}" if tipo else ""
    return f"Tengo estas opciones{de_que}:\n{filas}\n¿Cuál querés?"


def redactar_pregunta_por_faceta(faceta: str, valores: list[str], tipo: str | None = None) -> str:
    de_que = f" de {tipo}" if tipo else ""
    return f"¿Qué {faceta}{de_que} buscás? Tengo {', '.join(valores)}."


# ---------------------------------------------------------------------------
# La política: puras, sin LLM ni base
# ---------------------------------------------------------------------------

def decidir_accion_por_cantidad(cantidad_de_candidatos: int) -> str:
    """0 → no_tenemos · 1 → responder · 2 a MAX_LISTA → listar · más → preguntar."""
    if cantidad_de_candidatos == 0:
        return "no_tenemos"
    if cantidad_de_candidatos == 1:
        return "responder"
    if cantidad_de_candidatos <= MAX_LISTA:
        return "listar"
    return "preguntar"


def elegir_faceta_que_mas_separa(facetas_de_los_candidatos: list[dict],
                                 facetas_preguntadas: list[str],
                                 cantidad_de_candidatos: int) -> dict | None:
    """La de menor `separacion()` entre las no preguntadas que dejan menos
    candidatos que los que hay; la primera si empatan. None si ninguna sirve."""
    separacion_de_las_que_separan = []
    for faceta in facetas_de_los_candidatos:
        if faceta["nombre"] in facetas_preguntadas:
            continue
        separacion_de_la_faceta = separacion(faceta["valores"])
        if separacion_de_la_faceta < cantidad_de_candidatos:
            separacion_de_las_que_separan.append((separacion_de_la_faceta, faceta))
    if not separacion_de_las_que_separan:
        return None
    return min(separacion_de_las_que_separan, key=lambda par: par[0])[1]


def _conservar_candidatos_con_ids(candidatos: list[dict], ids: list[int]) -> list[dict]:
    ids_a_conservar = set(ids)
    return [candidato for candidato in candidatos if candidato["producto_id"] in ids_a_conservar]


# ---------------------------------------------------------------------------
# El estado
# ---------------------------------------------------------------------------

@dataclass(eq=False)   # dos pedidos son el mismo sólo si son el mismo objeto
class Pedido:
    id: int
    textos_del_cliente: list[str]
    slots: dict = field(default_factory=lambda: dict.fromkeys(SLOTS))
    candidatos: list[dict] = field(default_factory=list)   # [{producto_id, nombre}]
    le_dijiste: str | None = None
    ultima_accion_mostrada: dict | None = None    # la acción que produjo `le_dijiste`
    facetas_preguntadas: list[str] = field(default_factory=list)
    esperando_turno: bool = False   # necesita pregunta o lista y le tocó a otro
    cerrado: bool = False

    @property
    def texto(self) -> str:
        return unir(self.textos_del_cliente)

    def sumar(self, parte: dict) -> None:
        self.textos_del_cliente.append(parte["texto"])
        for slot in SLOTS:
            self.slots[slot] = parte.get(slot) or self.slots[slot]

    def ids_de_candidatos(self) -> list[int]:
        return [candidato["producto_id"] for candidato in self.candidatos]

    def resumen(self) -> dict:
        return {"pedido": self.id, "texto": self.texto, "slots": dict(self.slots),
                "candidatos": self.ids_de_candidatos(), "le_dijiste": self.le_dijiste,
                "preguntadas": list(self.facetas_preguntadas), "espera": self.esperando_turno,
                "cerrado": self.cerrado}


@dataclass
class RespuestaAlPedido:
    pedido: Pedido
    accion: dict
    texto: str


class _AnotacionesDelTurno:
    """Lo que se junta en un turno: llamadas, latencia, tokens, avisos y búsquedas."""

    def __init__(self):
        self.llamadas_por_clase = dict.fromkeys(CLASES, 0)
        self.latencia_acumulada_s = 0.0
        self.tokens_usados = {"entrada": 0, "salida": 0}
        self.llamadas_sin_tokens = 0
        self.avisos: list[str] = []
        self.busquedas: list[dict] = []

    def anotar_llamada_al_llm(self, clase: str, respuesta_del_llm: dict) -> None:
        self.llamadas_por_clase[clase] += 1
        self.latencia_acumulada_s += respuesta_del_llm.get("latencia_s") or 0
        tokens = respuesta_del_llm.get("uso") or {}
        if tokens.get("entrada") is None:
            self.llamadas_sin_tokens += 1
        for clase_de_tokens in self.tokens_usados:
            self.tokens_usados[clase_de_tokens] += tokens.get(clase_de_tokens) or 0
        self.avisos += [f"{clase}: {aviso}" for aviso in respuesta_del_llm.get("avisos") or []]


# ---------------------------------------------------------------------------
# β
# ---------------------------------------------------------------------------

class Beta:
    def __init__(self, *, modelo: str | None = None, completar_uso: bool = True,
                 interpretar_=interpretar, buscar_=buscar_pedido, filtrar_=filtrar,
                 facetas_=facetas, stock_=_stock, productos_=_leer_productos_para_facetas):
        self.modelo = modelo or MODELO_BETA
        self.completar_uso = completar_uso
        self.interpretar_, self.buscar_, self.filtrar_ = interpretar_, buscar_, filtrar_
        self.facetas_, self.stock_, self.productos_ = facetas_, stock_, productos_
        self.pedidos: list[Pedido] = []
        self.ids_devueltos_por_busquedas: set[int] = set()

    def __call__(self, historial: list[dict]) -> dict:
        anotaciones = _AnotacionesDelTurno()
        pedidos_mencionados = self._repartir_mensaje_entre_pedidos(historial[-1]["texto"],
                                                                   anotaciones)
        for pedido in pedidos_mencionados:
            self._actualizar_candidatos_del_pedido(pedido, anotaciones)
        pedidos_para_cerrar, pedidos_para_listar_o_preguntar = \
            self._separar_pedidos_que_reciben_accion(pedidos_mencionados)
        respuestas = self._cerrar_pedidos_con_cero_o_un_candidato(pedidos_para_cerrar)
        respuestas += self._atender_al_primero_y_postergar_al_resto(
            pedidos_para_listar_o_preguntar, anotaciones)
        if not respuestas:
            respuestas = self._repetir_lo_pendiente_del_primer_abierto(anotaciones)
        return self._armar_respuesta_del_turno(respuestas, anotaciones)

    def pedidos_abiertos(self) -> list[Pedido]:
        return [pedido for pedido in self.pedidos if not pedido.cerrado]

    def _opciones_de_las_llamadas_al_llm(self) -> dict:
        return {"modelo": self.modelo, "completar_uso": self.completar_uso}

    # 1. repartir el mensaje -------------------------------------------------

    def _repartir_mensaje_entre_pedidos(self, mensaje: str,
                                        anotaciones: _AnotacionesDelTurno) -> list[Pedido]:
        """→ los pedidos que recibieron una parte del mensaje, nuevos o abiertos."""
        pedidos_abiertos = self.pedidos_abiertos()
        if not pedidos_abiertos:
            return self._abrir_pedidos_del_mensaje(mensaje, anotaciones)
        return self._sumar_mensaje_a_pedidos_abiertos(mensaje, pedidos_abiertos, anotaciones)

    def _abrir_pedidos_del_mensaje(self, mensaje: str,
                                   anotaciones: _AnotacionesDelTurno) -> list[Pedido]:
        respuesta_de_interpretar = self.interpretar_(mensaje,
                                                     **self._opciones_de_las_llamadas_al_llm())
        anotaciones.anotar_llamada_al_llm("interpretar", respuesta_de_interpretar)
        partes = respuesta_de_interpretar.get("pedidos")
        if partes is None:
            anotaciones.avisos.append("interpretar sin respuesta: el mensaje entero es un pedido")
            partes = [{"texto": mensaje}]
        return [self._abrir_pedido(parte) for parte in partes]

    def _sumar_mensaje_a_pedidos_abiertos(self, mensaje: str, pedidos_abiertos: list[Pedido],
                                          anotaciones: _AnotacionesDelTurno) -> list[Pedido]:
        respuesta_de_interpretar = self.interpretar_(
            mensaje, abiertos=[{"texto": pedido.texto, "le_dijiste": pedido.le_dijiste}
                               for pedido in pedidos_abiertos],
            **self._opciones_de_las_llamadas_al_llm())
        anotaciones.anotar_llamada_al_llm("interpretar", respuesta_de_interpretar)
        partes = respuesta_de_interpretar.get("partes")
        if partes is None:
            indice_del_pendiente = next((indice for indice, pedido in enumerate(pedidos_abiertos)
                                         if pedido.le_dijiste), 0)
            anotaciones.avisos.append(
                "interpretar sin respuesta: el mensaje va al pedido "
                f"{pedidos_abiertos[indice_del_pendiente].id}, el de lo pendiente")
            partes = [{"pedido": indice_del_pendiente, "texto": mensaje}]
        pedidos_mencionados: list[Pedido] = []
        for parte in partes:
            if parte["pedido"] is None:
                pedido = self._abrir_pedido(parte)
            else:
                pedido = pedidos_abiertos[parte["pedido"]]
                pedido.sumar(parte)
            if pedido not in pedidos_mencionados:
                pedidos_mencionados.append(pedido)
        return pedidos_mencionados

    def _abrir_pedido(self, parte: dict) -> Pedido:
        pedido = Pedido(id=len(self.pedidos), textos_del_cliente=[])
        pedido.sumar(parte)
        self.pedidos.append(pedido)
        return pedido

    # 2. actualizar los candidatos -------------------------------------------

    def _actualizar_candidatos_del_pedido(self, pedido: Pedido,
                                          anotaciones: _AnotacionesDelTurno) -> None:
        """Con el texto acumulado: achica los guardados; si no tiene, o no encaja
        ninguno, busca de nuevo y filtra lo que trae la búsqueda."""
        if not pedido.candidatos:
            pedido.candidatos = self._buscar_y_filtrar_candidatos_nuevos(pedido, anotaciones)
            return
        ids_que_encajan = self._preguntar_al_llm_cuales_encajan(pedido, pedido.candidatos,
                                                                 anotaciones)
        if ids_que_encajan is None:
            anotaciones.avisos.append(
                f"pedido {pedido.id}: filtrar sin respuesta, quedan los guardados")
        elif ids_que_encajan:
            pedido.candidatos = _conservar_candidatos_con_ids(pedido.candidatos, ids_que_encajan)
        else:
            anotaciones.avisos.append(
                f"pedido {pedido.id}: no encaja ninguno de los guardados, búsqueda nueva")
            pedido.candidatos = self._buscar_y_filtrar_candidatos_nuevos(pedido, anotaciones)

    def _buscar_y_filtrar_candidatos_nuevos(self, pedido: Pedido,
                                            anotaciones: _AnotacionesDelTurno) -> list[dict]:
        encontrados = self._buscar_candidatos_nuevos(pedido, anotaciones)
        if not encontrados:
            return []
        ids_que_encajan = self._preguntar_al_llm_cuales_encajan(pedido, encontrados, anotaciones)
        if ids_que_encajan is None:
            anotaciones.avisos.append(
                f"pedido {pedido.id}: filtrar sin respuesta, quedan los {len(encontrados)} "
                "de la búsqueda")
            return encontrados
        return _conservar_candidatos_con_ids(encontrados, ids_que_encajan)

    def _buscar_candidatos_nuevos(self, pedido: Pedido,
                                  anotaciones: _AnotacionesDelTurno) -> list[dict]:
        """El top-K_BETA de la búsqueda; queda anotado y sus ids, en los devueltos."""
        encontrados = [{"producto_id": candidato["producto_id"], "nombre": candidato["nombre"]}
                       for candidato in self.buscar_({"texto": pedido.texto}, k=K_BETA)]
        ids_encontrados = [candidato["producto_id"] for candidato in encontrados]
        anotaciones.busquedas.append({"pedido": pedido.id, "texto": pedido.texto,
                                      "ids": ids_encontrados})
        self.ids_devueltos_por_busquedas |= set(ids_encontrados)
        return encontrados

    def _preguntar_al_llm_cuales_encajan(self, pedido: Pedido, candidatos: list[dict],
                                         anotaciones: _AnotacionesDelTurno) -> list[int] | None:
        """Los `producto_id` que encajan con el pedido; None si el LLM no respondió."""
        respuesta_de_filtrar = self.filtrar_(pedido.texto, candidatos,
                                             **self._opciones_de_las_llamadas_al_llm())
        anotaciones.anotar_llamada_al_llm("filtrar", respuesta_de_filtrar)
        return respuesta_de_filtrar.get("encajan")

    # 3. quién recibe acción -------------------------------------------------

    def _separar_pedidos_que_reciben_accion(
            self, pedidos_mencionados: list[Pedido]) -> tuple[list[Pedido], list[Pedido]]:
        """Los abiertos que cambiaron o esperan su turno → (los que se cierran con
        0 o 1 candidato, los que necesitan lista o pregunta), en orden de id."""
        pedidos_que_reciben_accion = [pedido for pedido in self.pedidos_abiertos()
                                      if pedido in pedidos_mencionados or pedido.esperando_turno]
        pedidos_para_cerrar, pedidos_para_listar_o_preguntar = [], []
        for pedido in pedidos_que_reciben_accion:
            if decidir_accion_por_cantidad(len(pedido.candidatos)) in ACCIONES_QUE_CIERRAN:
                pedidos_para_cerrar.append(pedido)
            else:
                pedidos_para_listar_o_preguntar.append(pedido)
        return pedidos_para_cerrar, pedidos_para_listar_o_preguntar

    # 4. cerrar los que tienen 0 o 1 candidato -------------------------------

    def _cerrar_pedidos_con_cero_o_un_candidato(
            self, pedidos_para_cerrar: list[Pedido]) -> list[RespuestaAlPedido]:
        stock_por_producto = self._leer_stock_de_los_unicos_candidatos(pedidos_para_cerrar)
        respuestas = []
        for pedido in pedidos_para_cerrar:
            if decidir_accion_por_cantidad(len(pedido.candidatos)) == "no_tenemos":
                respuestas.append(self._armar_accion_no_tenemos(pedido))
            else:
                respuestas.append(self._armar_accion_responder(pedido, stock_por_producto))
            pedido.cerrado = True
        return respuestas

    def _leer_stock_de_los_unicos_candidatos(self, pedidos: list[Pedido]) -> dict[int, float]:
        """Una sola consulta para todos; ninguna si no hay candidatos."""
        ids_a_consultar = [pedido.candidatos[0]["producto_id"] for pedido in pedidos
                           if pedido.candidatos]
        return self.stock_(ids_a_consultar) if ids_a_consultar else {}

    # 5. una pregunta por mensaje --------------------------------------------

    def _atender_al_primero_y_postergar_al_resto(
            self, pedidos_para_listar_o_preguntar: list[Pedido],
            anotaciones: _AnotacionesDelTurno) -> list[RespuestaAlPedido]:
        """El de id más bajo recibe su lista o pregunta; los demás esperan su turno."""
        if not pedidos_para_listar_o_preguntar:
            return []
        primero, *resto = pedidos_para_listar_o_preguntar
        for pedido in resto:
            pedido.esperando_turno = True
        primero.esperando_turno = False
        respuesta = self._listar_o_preguntar(primero, anotaciones)
        primero.le_dijiste, primero.ultima_accion_mostrada = respuesta.texto, respuesta.accion
        return [respuesta]

    def _listar_o_preguntar(self, pedido: Pedido,
                            anotaciones: _AnotacionesDelTurno) -> RespuestaAlPedido:
        """Con más de MAX_LISTA, pregunta por una faceta; si ninguna separa, lista
        los MAX_LISTA primeros."""
        if decidir_accion_por_cantidad(len(pedido.candidatos)) == "listar":
            return self._armar_accion_listar(pedido, pedido.candidatos)
        faceta = self._elegir_faceta_para_preguntar(pedido, anotaciones)
        if faceta is None:
            return self._armar_accion_listar(pedido, pedido.candidatos[:MAX_LISTA])
        pedido.facetas_preguntadas.append(faceta["nombre"])
        return self._armar_accion_preguntar(pedido, faceta)

    def _elegir_faceta_para_preguntar(self, pedido: Pedido,
                                      anotaciones: _AnotacionesDelTurno) -> dict | None:
        facetas_de_los_candidatos = self._pedir_facetas_de_los_candidatos(pedido, anotaciones)
        faceta = elegir_faceta_que_mas_separa(facetas_de_los_candidatos or [],
                                              pedido.facetas_preguntadas, len(pedido.candidatos))
        if faceta is None and facetas_de_los_candidatos is not None:
            anotaciones.avisos.append(f"pedido {pedido.id}: ninguna faceta nueva separa, "
                                      f"se listan los {MAX_LISTA} primeros")
        return faceta

    def _pedir_facetas_de_los_candidatos(self, pedido: Pedido,
                                         anotaciones: _AnotacionesDelTurno) -> list[dict] | None:
        """Las facetas en que difieren los candidatos; None si el LLM no respondió."""
        ids_de_candidatos = pedido.ids_de_candidatos()
        productos_por_id = self.productos_(ids_de_candidatos)
        respuesta_de_facetas = self.facetas_(
            [productos_por_id[producto_id] for producto_id in ids_de_candidatos],
            **self._opciones_de_las_llamadas_al_llm())
        anotaciones.anotar_llamada_al_llm("facetas", respuesta_de_facetas)
        if respuesta_de_facetas.get("facetas") is None:
            anotaciones.avisos.append(f"pedido {pedido.id}: facetas sin respuesta, se listan "
                                      f"los {MAX_LISTA} primeros")
        return respuesta_de_facetas.get("facetas")

    # 6 y 7. lo pendiente y la respuesta -------------------------------------

    def _repetir_lo_pendiente_del_primer_abierto(
            self, anotaciones: _AnotacionesDelTurno) -> list[RespuestaAlPedido]:
        """Un mensaje sin nada nuevo ("gracias"): la última lista o pregunta del
        primer pedido abierto, otra vez."""
        pedidos_abiertos = self.pedidos_abiertos()
        if not pedidos_abiertos or pedidos_abiertos[0].ultima_accion_mostrada is None:
            return []
        pedido = pedidos_abiertos[0]
        anotaciones.avisos.append(f"nada nuevo: se repite lo pendiente del pedido {pedido.id}")
        accion = {**pedido.ultima_accion_mostrada, **self._campos_comunes_de_la_accion(pedido)}
        return [RespuestaAlPedido(pedido, accion, pedido.le_dijiste)]

    def _armar_respuesta_del_turno(self, respuestas: list[RespuestaAlPedido],
                                   anotaciones: _AnotacionesDelTurno) -> dict:
        respuestas = sorted(respuestas, key=lambda respuesta: respuesta.pedido.id)
        texto = "\n".join(respuesta.texto for respuesta in respuestas) or "¿Qué estás buscando?"
        return {"texto": texto, "acciones": [respuesta.accion for respuesta in respuestas],
                "llamadas_llm": sum(anotaciones.llamadas_por_clase.values()),
                "latencia_s": round(anotaciones.latencia_acumulada_s, 2),
                "termina": bool(self.pedidos) and not self.pedidos_abiertos(),
                "busquedas": anotaciones.busquedas,
                "uso": {**anotaciones.tokens_usados, "sin_uso": anotaciones.llamadas_sin_tokens},
                "avisos": anotaciones.avisos,
                "estado": {"pedidos": [pedido.resumen() for pedido in self.pedidos],
                           "llamadas": anotaciones.llamadas_por_clase}}

    # las acciones: arman, no cambian el estado ------------------------------

    def _campos_comunes_de_la_accion(self, pedido: Pedido) -> dict:
        return {"pedido": pedido.id, "texto": pedido.texto, "slots": dict(pedido.slots),
                "candidatos": [{"producto_id": producto_id}
                               for producto_id in pedido.ids_de_candidatos()]}

    def _armar_accion_no_tenemos(self, pedido: Pedido) -> RespuestaAlPedido:
        accion = {**self._campos_comunes_de_la_accion(pedido), "accion": "no_tenemos"}
        return RespuestaAlPedido(pedido, accion, redactar_no_tenemos(pedido.textos_del_cliente[0]))

    def _armar_accion_responder(self, pedido: Pedido,
                                stock_por_producto: dict[int, float]) -> RespuestaAlPedido:
        candidato = pedido.candidatos[0]
        stock = stock_por_producto.get(candidato["producto_id"], 0)
        disponible = stock > 0
        accion = {**self._campos_comunes_de_la_accion(pedido), "accion": "responder",
                  "producto_id": candidato["producto_id"], "disponible": disponible,
                  "stock": stock,
                  "id_inventado": candidato["producto_id"] not in self.ids_devueltos_por_busquedas,
                  "disponible_falso": disponible != (stock > 0)}
        return RespuestaAlPedido(pedido, accion,
                                 redactar_respuesta_con_disponibilidad(candidato["nombre"],
                                                                       disponible))

    def _armar_accion_listar(self, pedido: Pedido,
                             candidatos_a_mostrar: list[dict]) -> RespuestaAlPedido:
        opciones = [candidato["producto_id"] for candidato in candidatos_a_mostrar]
        accion = {**self._campos_comunes_de_la_accion(pedido), "accion": "listar",
                  "opciones": opciones,
                  "ids_inventados": [producto_id for producto_id in opciones
                                     if producto_id not in self.ids_devueltos_por_busquedas]}
        texto = redactar_lista_de_opciones([candidato["nombre"]
                                            for candidato in candidatos_a_mostrar],
                                           pedido.slots["tipo"])
        return RespuestaAlPedido(pedido, accion, texto)

    def _armar_accion_preguntar(self, pedido: Pedido, faceta: dict) -> RespuestaAlPedido:
        valores_de_los_candidatos = (faceta["valores"][producto_id]
                                     for producto_id in pedido.ids_de_candidatos())
        valores = list(dict.fromkeys(valor for valor in valores_de_los_candidatos
                                     if valor is not None))
        accion = {**self._campos_comunes_de_la_accion(pedido), "accion": "preguntar",
                  "faceta": faceta["nombre"], "valores": valores,
                  "separacion": round(separacion(faceta["valores"]), 2)}
        return RespuestaAlPedido(pedido, accion,
                                 redactar_pregunta_por_faceta(faceta["nombre"], valores,
                                                              pedido.slots["tipo"]))
