"""Caracterización de β: la respuesta entera de cada turno y cada llamada a sus
dependencias, contra un snapshot tomado antes del refactor del 13/10/2026.

`test_beta.py` prueba las decisiones una por una; esto fija TODO lo que sale
(texto, acciones, avisos, estado, búsquedas, tokens) y todo lo que se les
manda al LLM, a la búsqueda y a la base, en orden. Un cambio de comportamiento,
aunque sea el texto de un aviso, rompe el test.

Para regenerar el snapshot (sólo si el cambio de comportamiento es buscado):

    REGENERAR_CARACTERIZACION=1 python -m pytest tests/test_beta_caracterizacion.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_beta import CATALOGO, Interpretar, _llamada, buscar, facetas, filtrar

from app.conversacion.beta import Beta

RUTA_SNAPSHOT = Path(__file__).with_name("beta_caracterizacion.json")


def _copia_serializable(valor):
    return json.loads(json.dumps(valor, ensure_ascii=False))


def _grabar(nombre: str, funcion, llamadas: list[dict]):
    """La función, que además anota con qué argumentos la llamaron."""
    def grabada(*args, **kwargs):
        llamadas.append(_copia_serializable(
            {"dependencia": nombre, "args": list(args), "kwargs": kwargs}))
        return funcion(*args, **kwargs)
    return grabada


# ---------------------------------------------------------------------------
# dependencias que fallan o devuelven poco, para las ramas de borde
# ---------------------------------------------------------------------------

def _filtrar_roto(texto, candidatos, **kwargs):
    return _llamada(encajan=None, avisos=["429 x"])


def _filtrar_sin_uso(texto, candidatos, **kwargs):
    return {**filtrar(texto, candidatos), "uso": None}


def _facetas_sin_respuesta(productos, **kwargs):
    return _llamada(facetas=None)


def _filtrar_que_falla_desde_la_segunda_llamada():
    llamadas_hechas = []

    def filtrar_que_falla(texto, candidatos, **kwargs):
        llamadas_hechas.append(texto)
        if len(llamadas_hechas) > 1:
            return _llamada(encajan=None, avisos=["timeout"])
        return filtrar(texto, candidatos)
    return filtrar_que_falla


def _buscar_sin_resultados_para_nada(pedido, k):
    return [] if pedido["texto"].startswith("nada") else buscar(pedido, k)


# ---------------------------------------------------------------------------
# escenarios: guion de interpretar, mensajes y dependencias distintas
# ---------------------------------------------------------------------------

ESCENARIOS = {
    "cero_es_no_tenemos": {"guion": {"auriculares": ["auriculares"]},
                           "mensajes": ["auriculares"]},
    "uno_con_stock": {"guion": {"goma": ["goma"]}, "mensajes": ["goma"], "stock": {10: 3.0}},
    "uno_agotado": {"guion": {"goma": ["goma"]}, "mensajes": ["goma"], "stock": {10: 0.0}},
    "de_dos_a_cuatro_lista": {"guion": {"cartulina verde": ["cartulina verde"]},
                              "mensajes": ["cartulina verde"]},
    "cinco_o_mas_pregunta": {"guion": {"cuaderno": ["cuaderno"]}, "mensajes": ["cuaderno"]},
    "filtra_los_guardados": {
        "guion": {"cartulina verde": ["cartulina verde"], "la pastel": [(0, "la pastel")]},
        "mensajes": ["cartulina verde", "la pastel"]},
    "no_queda_ninguno_busca_de_nuevo": {
        "guion": {"cartulina verde": ["cartulina verde"], "x": [(0, "oscuro pastel")]},
        "mensajes": ["cartulina verde", "x"]},
    "pregunta_que_no_achica": {
        "guion": {"cuaderno": ["cuaderno"], "nomás": [(0, "nomás")], "ni idea": [(0, "ni idea")]},
        "mensajes": ["cuaderno", "nomás", "ni idea"]},
    "la_respuesta_achica": {
        "guion": {"cuaderno": ["cuaderno"], "rojo": [(0, "rojo")], "a5": [(0, "a5")]},
        "mensajes": ["cuaderno", "rojo", "a5"]},
    "una_pregunta_por_mensaje": {"guion": {"m1": ["cartulina verde", "birome", "goma"]},
                                 "mensajes": ["m1"]},
    "el_que_espera_recibe_su_accion": {
        "guion": {"m1": ["cartulina verde", "birome"], "la pastel": [(0, "la pastel")]},
        "mensajes": ["m1", "la pastel"]},
    "el_que_cambio_y_espera": {
        "guion": {"m1": ["cartulina verde", "cuaderno"], "m2": [(0, "cartulina"), (1, "cuaderno")],
                  "m3": [(0, "la pastel")]},
        "mensajes": ["m1", "m2", "m3"]},
    "ids_de_pedido_estables": {
        "guion": {"m1": ["goma", "cartulina verde"], "la oscuro": [(0, "la oscuro")]},
        "mensajes": ["m1", "la oscuro"]},
    "parte_nueva_a_mitad": {
        "guion": {"cartulina verde": ["cartulina verde"], "m2": [(0, "la pastel"), (None, "goma")]},
        "mensajes": ["cartulina verde", "m2"]},
    "interpretar_sin_respuesta_sin_abiertos": {"guion": {"goma de borrar": None},
                                               "mensajes": ["goma de borrar"]},
    "interpretar_sin_respuesta_con_abiertos": {
        "guion": {"m1": ["cartulina verde", "birome"], "la pastel": None},
        "mensajes": ["m1", "la pastel"]},
    "filtrar_sin_respuesta_en_busqueda_nueva": {
        "guion": {"cartulina verde": ["cartulina verde"]}, "mensajes": ["cartulina verde"],
        "dependencias": lambda: {"filtrar_": _filtrar_roto}},
    "facetas_sin_respuesta": {"guion": {"cuaderno": ["cuaderno"]}, "mensajes": ["cuaderno"],
                              "dependencias": lambda: {"facetas_": _facetas_sin_respuesta}},
    "nada_nuevo_repite_la_lista": {
        "guion": {"cartulina verde": ["cartulina verde"], "gracias": []},
        "mensajes": ["cartulina verde", "gracias"]},
    "mensaje_sin_productos_al_principio": {"guion": {"hola": []}, "mensajes": ["hola"]},
    "controles_en_cero": {
        "guion": {"m1": ["cartulina verde", "goma"], "la pastel": [(0, "la pastel")]},
        "mensajes": ["m1", "la pastel"]},
    "llamadas_sin_uso": {"guion": {"goma": ["goma"]}, "mensajes": ["goma"],
                         "dependencias": lambda: {"filtrar_": _filtrar_sin_uso}},
    "otro_modelo": {"guion": {"goma": ["goma"]}, "mensajes": ["goma"], "modelo": "groq:x"},
    # ramas que test_beta.py no prueba
    "guardados_con_filtrar_sin_respuesta": {
        "guion": {"cartulina verde": ["cartulina verde"], "la pastel": [(0, "la pastel")]},
        "mensajes": ["cartulina verde", "la pastel"],
        "dependencias": lambda: {"filtrar_": _filtrar_que_falla_desde_la_segunda_llamada()}},
    "busqueda_vacia": {"guion": {"nada": ["nada parecido"]}, "mensajes": ["nada"],
                       "dependencias": lambda: {"buscar_": _buscar_sin_resultados_para_nada}},
    "dos_partes_al_mismo_pedido": {
        "guion": {"cartulina verde": ["cartulina verde"], "m2": [(0, "verde"), (0, "pastel")]},
        "mensajes": ["cartulina verde", "m2"]},
    "resuelto_mientras_esperaba": {
        "guion": {"m1": ["cartulina verde", "birome"], "m2": [(1, "negra")],
                  "m3": [(0, "la pastel")]},
        "mensajes": ["m1", "m2", "m3"]},
    "gracias_despues_de_una_pregunta": {
        "guion": {"cuaderno": ["cuaderno"], "gracias": []},
        "mensajes": ["cuaderno", "gracias"]},
}


def _correr_escenario(escenario: dict) -> list[dict]:
    """Cada turno → su respuesta entera y las llamadas a las dependencias."""
    stock_por_producto = escenario.get("stock", {})
    dependencias = {
        "interpretar_": Interpretar(escenario["guion"]), "buscar_": buscar,
        "filtrar_": filtrar, "facetas_": facetas,
        "stock_": lambda ids: {i: stock_por_producto.get(i, 10.0) for i in ids},
        "productos_": lambda ids: {i: {"producto_id": i, "nombre": CATALOGO[i]} for i in ids},
    }
    dependencias.update(escenario.get("dependencias", dict)())
    llamadas: list[dict] = []
    grabadas = {nombre: _grabar(nombre, funcion, llamadas)
                for nombre, funcion in dependencias.items()}
    beta = Beta(modelo=escenario.get("modelo"), **grabadas)
    turnos = []
    for mensaje in escenario["mensajes"]:
        del llamadas[:]
        respuesta = beta([{"rol": "cliente", "texto": mensaje}])
        turnos.append(_copia_serializable({"mensaje": mensaje, "respuesta": respuesta,
                                           "llamadas": llamadas}))
    return turnos


def _leer_snapshot() -> dict:
    return json.loads(RUTA_SNAPSHOT.read_text(encoding="utf-8"))


def test_regenerar_snapshot():
    if not os.environ.get("REGENERAR_CARACTERIZACION"):
        pytest.skip("sólo con REGENERAR_CARACTERIZACION=1")
    snapshot = {nombre: _correr_escenario(escenario) for nombre, escenario in ESCENARIOS.items()}
    RUTA_SNAPSHOT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")


@pytest.mark.parametrize("nombre", list(ESCENARIOS))
def test_beta_responde_igual_que_el_snapshot(nombre):
    assert _correr_escenario(ESCENARIOS[nombre]) == _leer_snapshot()[nombre]
