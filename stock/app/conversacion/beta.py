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
1. Interpretar. Sin pedidos abiertos, `interpretar(mensaje)` —la llamada del
   piso, con su caché—; con abiertos, `interpretar(mensaje, abiertos=…)` (5.3):
   cada parte va a su pedido o abre uno nuevo.
2. Filtrar (5.2) cada pedido que recibió algo, con su texto acumulado: sobre
   sus candidatos guardados; si no tiene, o no queda ninguno, `buscar_pedido`
   (top-10, la misma búsqueda que el piso y α) y el filtro sobre esos.
3. La acción, por cantidad: 0 → `no_tenemos`; 1 → `responder`, con
   `disponible = stock > 0`; 2 a 4 → `listar`; 5 o más → `preguntar` por la
   faceta de menor `separacion()` entre las no preguntadas (5.1). Sin faceta
   que separe, se listan los 4 primeros. `no_tenemos` y `responder` cierran el
   pedido.
4. Una pregunta por mensaje: todo lo resuelto va en este mensaje; de los que
   necesitan pregunta o lista, sólo el de id más bajo. Los demás esperan sin
   acción y la reciben en un turno siguiente, aunque el cliente no los nombre.
5. El texto, por plantilla (`texto_*`), sin LLM.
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

__all__ = ["MODELO_BETA", "K_BETA", "MAX_LISTA", "Beta", "Pedido", "texto_responder",
           "texto_no_tenemos", "texto_lista", "texto_pregunta"]

MODELO_BETA = os.environ.get("MODELO_BETA", "groq:qwen/qwen3.8-27b")
K_BETA = 10     # el top-k de la búsqueda, como el piso y α
MAX_LISTA = 4   # de 2 a 4 se lista; con más se pregunta
SLOTS = ("tipo", "marca", "color")
CLASES = ("interpretar", "filtrar", "facetas")

_COLUMNAS = ("SELECT id AS producto_id, nombre, tipo, marca, color, contenido_valor, "
             "contenido_unidad FROM producto WHERE id = ANY(%s)")


def _productos(ids: list[int], cx=None) -> dict[int, dict]:
    """Las filas de `producto` que mira `facetas()`, por id."""
    with transaccion(cx) as cx_:
        return {f["producto_id"]: dict(f) for f in cx_.execute(_COLUMNAS, (ids,)).fetchall()}


# ---------------------------------------------------------------------------
# Plantillas
# ---------------------------------------------------------------------------

def texto_responder(nombre: str, disponible: bool) -> str:
    n = nombre_visible(nombre)
    return (f"Tengo {n}, disponible." if disponible
            else f"Tengo {n}, pero está agotado en este momento.")


def texto_no_tenemos(texto: str) -> str:
    return f"No tenemos {texto}."


def texto_lista(nombres: list[str]) -> str:
    filas = "\n".join(f"{i}. {nombre_visible(n)}" for i, n in enumerate(nombres, 1))
    return f"Tengo estas opciones:\n{filas}\n¿Cuál querés?"


def texto_pregunta(faceta: str, valores: list[str]) -> str:
    return f"¿Qué {faceta} buscás? Tengo {', '.join(valores)}."


# ---------------------------------------------------------------------------
# El estado
# ---------------------------------------------------------------------------

@dataclass
class Pedido:
    id: int
    textos: list[str]
    slots: dict = field(default_factory=lambda: dict.fromkeys(SLOTS))
    candidatos: list[dict] = field(default_factory=list)   # [{producto_id, nombre}]
    le_dijiste: str | None = None
    ultima: dict | None = None        # la acción que produjo `le_dijiste`
    preguntadas: list[str] = field(default_factory=list)
    espera: bool = False              # necesita pregunta o lista y le tocó a otro
    cerrado: bool = False

    @property
    def texto(self) -> str:
        return unir(self.textos)

    def sumar(self, parte: dict) -> None:
        self.textos.append(parte["texto"])
        for k in SLOTS:
            self.slots[k] = parte.get(k) or self.slots[k]

    def ids(self) -> list[int]:
        return [c["producto_id"] for c in self.candidatos]

    def resumen(self) -> dict:
        return {"pedido": self.id, "texto": self.texto, "slots": dict(self.slots),
                "candidatos": self.ids(), "le_dijiste": self.le_dijiste,
                "preguntadas": list(self.preguntadas), "espera": self.espera,
                "cerrado": self.cerrado}


class _Turno:
    """Lo que se junta en un turno: llamadas, latencia, tokens, avisos y búsquedas."""

    def __init__(self):
        self.llamadas = dict.fromkeys(CLASES, 0)
        self.latencia = 0.0
        self.uso = {"entrada": 0, "salida": 0}
        self.sin_uso = 0
        self.avisos: list[str] = []
        self.busquedas: list[dict] = []

    def contar(self, clase: str, r: dict) -> None:
        self.llamadas[clase] += 1
        self.latencia += r.get("latencia_s") or 0
        uso = r.get("uso") or {}
        if uso.get("entrada") is None:
            self.sin_uso += 1
        for k in self.uso:
            self.uso[k] += uso.get(k) or 0
        self.avisos += [f"{clase}: {a}" for a in r.get("avisos") or []]


# ---------------------------------------------------------------------------
# β
# ---------------------------------------------------------------------------

class Beta:
    def __init__(self, *, modelo: str | None = None, completar_uso: bool = True,
                 interpretar_=interpretar, buscar_=buscar_pedido, filtrar_=filtrar,
                 facetas_=facetas, stock_=_stock, productos_=_productos):
        self.modelo = modelo or MODELO_BETA
        self.completar_uso = completar_uso
        self.interpretar_, self.buscar_, self.filtrar_ = interpretar_, buscar_, filtrar_
        self.facetas_, self.stock_, self.productos_ = facetas_, stock_, productos_
        self.pedidos: list[Pedido] = []
        self.vistos: set[int] = set()   # todo id que devolvió una búsqueda

    def _opciones(self) -> dict:
        return {"modelo": self.modelo, "completar_uso": self.completar_uso}

    def abiertos(self) -> list[Pedido]:
        return [p for p in self.pedidos if not p.cerrado]

    def _nuevoPedido(self, parte: dict) -> Pedido:
        p = Pedido(id=len(self.pedidos), textos=[])
        p.sumar(parte)
        self.pedidos.append(p)
        return p

    # 1. interpretar ---------------------------------------------------------

    def _interpretar(self, mensaje: str, t: _Turno) -> list[Pedido]:
        """El mensaje → los pedidos que recibieron algo, nuevos o abiertos."""
        abiertos = self.abiertos()

        if not abiertos:
            r = self.interpretar_(mensaje, **self._opciones())
            t.contar("interpretar", r)
            pedidos = r.get("pedidos")
            if pedidos is None:
                t.avisos.append("interpretar sin respuesta: el mensaje entero es un pedido")
                pedidos = [{"texto": mensaje}]
            return [self._nuevoPedido(p) for p in pedidos]
        
        r = self.interpretar_(mensaje, abiertos=[{"texto": p.texto, "le_dijiste": p.le_dijiste}
                                                 for p in abiertos], **self._opciones())
        t.contar("interpretar", r)
        partes = r.get("partes")
        if partes is None:
            destino = next((i for i, p in enumerate(abiertos) if p.le_dijiste), 0)
            t.avisos.append("interpretar sin respuesta: el mensaje va al pedido "
                            f"{abiertos[destino].id}, el de lo pendiente")
            partes = [{"pedido": destino, "texto": mensaje}]
        tocados: list[Pedido] = []
        for parte in partes:
            if parte["pedido"] is None:
                p = self._nuevoPedido(parte)
            else:
                p = abiertos[parte["pedido"]]
                p.sumar(parte)
            if p not in tocados:
                tocados.append(p)
        return tocados

    # 2. filtrar -------------------------------------------------------------

    def _filtrar(self, p: Pedido, t: _Turno) -> None:
        """Los candidatos de `p` con su texto acumulado: los guardados, o una búsqueda nueva."""
        
        if p.candidatos:
            r = self.filtrar_(p.texto, p.candidatos, **self._opciones())
            t.contar("filtrar", r)
            if r.get("encajan") is None:
                t.avisos.append(f"pedido {p.id}: filtrar sin respuesta, quedan los guardados")
                return
            if r["encajan"]:
                quedan = set(r["encajan"])
                p.candidatos = [c for c in p.candidatos if c["producto_id"] in quedan]
                return
            t.avisos.append(f"pedido {p.id}: no encaja ninguno de los guardados, búsqueda nueva")
        
        top = [{"producto_id": c["producto_id"], "nombre": c["nombre"]}
               for c in self.buscar_({"texto": p.texto}, k=K_BETA)]
        
        t.busquedas.append({"pedido": p.id, "texto": p.texto,
                            "ids": [c["producto_id"] for c in top]})
        self.vistos |= {c["producto_id"] for c in top}
        
        if not top:
            p.candidatos = []
            return
        
        r = self.filtrar_(p.texto, top, **self._opciones())
        t.contar("filtrar", r)

        if r.get("encajan") is None:
            t.avisos.append(f"pedido {p.id}: filtrar sin respuesta, quedan los {len(top)} "
                            "de la búsqueda")
            p.candidatos = top
            return
        quedan = set(r["encajan"])
        p.candidatos = [c for c in top if c["producto_id"] in quedan]

    # 3. la acción -----------------------------------------------------------

    def _base(self, p: Pedido) -> dict:
        return {"pedido": p.id, "texto": p.texto, "slots": dict(p.slots),
                "candidatos": [{"producto_id": i} for i in p.ids()]}

    def _listar(self, p: Pedido, candidatos: list[dict]) -> tuple[dict, str]:
        opciones = [c["producto_id"] for c in candidatos]
        accion = {**self._base(p), "accion": "listar", "opciones": opciones,
                  "ids_inventados": [i for i in opciones if i not in self.vistos]}
        return accion, texto_lista([c["nombre"] for c in candidatos])

    def _preguntar(self, p: Pedido, t: _Turno) -> tuple[dict, str]:
        """La faceta que más separa entre las no preguntadas; si no hay, la lista."""
        ids = p.ids()
        filas = self.productos_(ids)
        r = self.facetas_([filas[i] for i in ids], **self._opciones())
        t.contar("facetas", r)
        if r.get("facetas") is None:
            t.avisos.append(f"pedido {p.id}: facetas sin respuesta, se listan los "
                            f"{MAX_LISTA} primeros")
        opciones = [f for f in r.get("facetas") or []
                    if f["nombre"] not in p.preguntadas
                    and separacion(f["valores"]) < len(ids)]
        if not opciones:
            if r.get("facetas") is not None:
                t.avisos.append(f"pedido {p.id}: ninguna faceta nueva separa, se listan los "
                                f"{MAX_LISTA} primeros")
            return self._listar(p, p.candidatos[:MAX_LISTA])
        f = min(opciones, key=lambda f: separacion(f["valores"]))   # min: la primera si empatan
        valores = list(dict.fromkeys(v for v in (f["valores"][i] for i in ids) if v is not None))
        p.preguntadas.append(f["nombre"])
        accion = {**self._base(p), "accion": "preguntar", "faceta": f["nombre"],
                  "valores": valores, "separacion": round(separacion(f["valores"]), 2)}
        return accion, texto_pregunta(f["nombre"], valores)

    def _resolver(self, p: Pedido, stocks: dict[int, float]) -> tuple[dict, str]:
        """0 o 1 candidato → `no_tenemos` o `responder`, y el pedido se cierra."""
        p.cerrado = True
        if not p.candidatos:
            return {**self._base(p), "accion": "no_tenemos"}, texto_no_tenemos(p.textos[0])
        c = p.candidatos[0]
        stock = stocks.get(c["producto_id"], 0)
        disponible = stock > 0
        accion = {**self._base(p), "accion": "responder", "producto_id": c["producto_id"],
                  "disponible": disponible, "stock": stock,
                  "id_inventado": c["producto_id"] not in self.vistos,
                  "disponible_falso": disponible != (stock > 0)}
        return accion, texto_responder(c["nombre"], disponible)

    # el turno ---------------------------------------------------------------

    def __call__(self, historial: list[dict]) -> dict:
        t = _Turno()
        tocados = self._interpretar(historial[-1]["texto"], t)
        
        for p in tocados:
            self._filtrar(p, t)

        # Quién recibe acción: lo que cambió y lo que quedó esperando su pregunta o lista.
        en_juego = [p for p in self.abiertos() if p in tocados or p.espera]
        a_resolver = [p for p in en_juego if len(p.candidatos) <= 1]
        a_preguntar = [p for p in en_juego if len(p.candidatos) > 1]
        stocks = self.stock_([p.candidatos[0]["producto_id"] for p in a_resolver
                              if p.candidatos]) if any(p.candidatos for p in a_resolver) else {}
        salida: list[tuple[Pedido, dict, str]] = [(p, *self._resolver(p, stocks))
                                                  for p in a_resolver]
        for p in a_preguntar[1:]:
            p.espera = True
        if a_preguntar:
            p = a_preguntar[0]
            p.espera = False
            accion, texto = (self._listar(p, p.candidatos) if len(p.candidatos) <= MAX_LISTA
                             else self._preguntar(p, t))
            p.le_dijiste, p.ultima = texto, accion
            salida.append((p, accion, texto))
            
        if not salida and self.abiertos():
            p = self.abiertos()[0]
            if p.ultima is not None:
                t.avisos.append(f"nada nuevo: se repite lo pendiente del pedido {p.id}")
                salida.append((p, {**p.ultima, **self._base(p)}, p.le_dijiste))
        salida.sort(key=lambda x: x[0].id)

        acciones = [a for _, a, _ in salida]
        texto = "\n".join(x for _, _, x in salida) or "¿Qué estás buscando?"
        return {"texto": texto, "acciones": acciones,
                "llamadas_llm": sum(t.llamadas.values()),
                "latencia_s": round(t.latencia, 2),
                "termina": bool(self.pedidos) and not self.abiertos(),
                "busquedas": t.busquedas,
                "uso": {**t.uso, "sin_uso": t.sin_uso},
                "avisos": t.avisos,
                "estado": {"pedidos": [p.resumen() for p in self.pedidos],
                           "llamadas": t.llamadas}}
