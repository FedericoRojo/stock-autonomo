"""registro.py — escribir y leer una conversación, turno por turno.

    from app.conversacion.registro import abrir, anotar, cerrar, leer
    cid = abrir("piso", corrida="piso-1", caso="c03-b", objetivos=[...])
    anotar(cid, "cliente", "hola, necesito cartulina verde")
    anotar(cid, "sistema", "Tengo la verde oscuro", detalle=[...], llamadas_llm=1,
           latencia_s=17.9)
    cerrar(cid)
    leer(cid)   # → {**conversacion, "turnos": [...]}

Etapa 3.2 del plan de búsqueda conversacional. Las tablas son `conversacion` y
`turno` de `schema.sql`: de lo que queda acá salen todas las métricas, así que
`scripts/simular.py --informe` las recalcula leyendo sólo esto.

`anotar` numera solo: el turno nuevo es el último + 1. Con `UNIQUE
(conversacion_id, n)`, dos escrituras del mismo turno fallan en vez de quedar
duplicadas. Como el resto de la app, cada función acepta la conexión de quien
llama (`transaccion`): sin ella abre y commitea la suya.
"""

from __future__ import annotations

from psycopg.types.json import Jsonb

from ..base.db import transaccion

__all__ = ["ORIGENES", "ROLES", "abrir", "anotar", "cerrar", "leer"]

ORIGENES = ("simulador", "chat")
ROLES = ("cliente", "sistema")


def abrir(sistema: str, *, corrida: str | None = None, caso: str | None = None,
          origen: str = "simulador", objetivos: list[dict] | None = None,
          cx=None) -> int:
    """Una conversación nueva → su id."""
    if origen not in ORIGENES:
        raise ValueError(f"origen tiene que ser uno de {ORIGENES}, no {origen!r}")
    with transaccion(cx) as cx_:
        return cx_.execute(
            "INSERT INTO conversacion (corrida, sistema, caso, origen, objetivos) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (corrida, sistema, caso, origen,
             None if objetivos is None else Jsonb(objetivos))).fetchone()["id"]


def anotar(conversacion_id: int, rol: str, texto: str, *, detalle=None,
           llamadas_llm: int = 0, latencia_s: float | None = None, cx=None) -> int:
    """Un turno al final de la conversación → su número `n`."""
    if rol not in ROLES:
        raise ValueError(f"rol tiene que ser uno de {ROLES}, no {rol!r}")
    with transaccion(cx) as cx_:
        return cx_.execute(
            "INSERT INTO turno (conversacion_id, n, rol, texto, detalle, llamadas_llm, "
            "latencia_s) "
            "SELECT %s, coalesce(max(n), 0) + 1, %s, %s, %s, %s, %s "
            "FROM turno WHERE conversacion_id = %s RETURNING n",
            (conversacion_id, rol, texto, None if detalle is None else Jsonb(detalle),
             llamadas_llm, latencia_s, conversacion_id)).fetchone()["n"]


def cerrar(conversacion_id: int, cx=None) -> None:
    """Marca la hora de cierre. Cerrar dos veces deja la primera."""
    with transaccion(cx) as cx_:
        cx_.execute("UPDATE conversacion SET cerrada = coalesce(cerrada, now()) "
                    "WHERE id = %s", (conversacion_id,))


def leer(conversacion_id: int, cx=None) -> dict | None:
    """La conversación con sus turnos en orden, o None si no existe."""
    with transaccion(cx) as cx_:
        conv = cx_.execute("SELECT * FROM conversacion WHERE id = %s",
                           (conversacion_id,)).fetchone()
        if conv is None:
            return None
        turnos = cx_.execute("SELECT * FROM turno WHERE conversacion_id = %s ORDER BY n",
                             (conversacion_id,)).fetchall()
    return {**conv, "turnos": turnos}
