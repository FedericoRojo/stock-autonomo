"""Tests de la etapa 3.1 (casos y guiones) que corren sin red y sin base.

La forma de `imagenes/casos_simulador.json`: cada caso trae su guion
(`mensajes`, escritos a mano) y sus objetivos. Que los ids existan en la base
lo comprueba el bucle al correr; acá se mira que caigan en los rangos del
catálogo (sembrado 1–68, cargados 97–131).
"""

import json

from scripts.catalogo import DIR_IMAGENES

RUTA_CASOS = DIR_IMAGENES / "casos_simulador.json"
IDS_CATALOGO = set(range(1, 69)) | set(range(97, 132))
DIFICULTADES = {"precisa", "ambigua entre variantes", "semántica", "coloquial",
                "ambigua entre rubros", "varios productos", "inexistente", "agotado"}


def _casos():
    return json.loads(RUTA_CASOS.read_text(encoding="utf-8"))


def test_casos_ids_unicos_y_dificultad():
    casos = _casos()
    assert len({c["id"] for c in casos}) == len(casos) == 32
    assert all(c["dificultad"] in DIFICULTADES for c in casos)


def test_casos_guion_no_vacio():
    for c in _casos():
        assert c["mensajes"], c["id"]
        assert all(isinstance(m, str) and m.strip() for m in c["mensajes"]), c["id"]
        assert len(c["mensajes"]) <= 4, c["id"]


def test_casos_guion_no_repite_mensajes():
    for c in _casos():
        assert len(set(c["mensajes"])) == len(c["mensajes"]), c["id"]


def test_casos_cada_objetivo_trae_producto_o_descripcion():
    for c in _casos():
        assert c["objetivos"], c["id"]
        for o in c["objetivos"]:
            if o["producto_id"] is None:
                assert o["descripcion"], c["id"]
                assert c["dificultad"] == "inexistente"
            else:
                assert o["producto_id"] in IDS_CATALOGO, c["id"]


def test_casos_agotados_son_los_dos_elegidos():
    """57 (vóley) y 55 (cartulina verde pastel): de acá los lee `preparar_etapa3`."""
    agotados = {o["producto_id"] for c in _casos() for o in c["objetivos"] if o["agotado"]}
    assert agotados == {55, 57}


def test_casos_varios_productos_tienen_varios_objetivos():
    for c in _casos():
        assert (len(c["objetivos"]) > 1) == (c["dificultad"] == "varios productos"), c["id"]


def test_casos_pares_comparten_el_primer_mensaje():
    """Los que quieren variantes distintas arrancan igual: así se ve si el
    sistema pregunta cuando hace falta."""
    por_id = {c["id"]: c for c in _casos()}
    for a, b in [("c03-a", "c03-b"), ("t01", "t02"), ("t03", "t04"), ("t05", "t06")]:
        assert por_id[a]["mensajes"][0] == por_id[b]["mensajes"][0]
        assert por_id[a]["objetivos"] != por_id[b]["objetivos"]


def test_casos_la_mitad():
    """Los 16 de la etapa 4 (06/10/2026): con los dos agotados, todas las
    dificultades y el par c03-a / c03-b."""
    mitad = [c for c in _casos() if c.get("mitad")]
    assert {c["id"] for c in mitad} == {"c01", "c03-a", "c03-b", "c04-c", "c05", "c08", "c10",
                                        "c11", "c13", "c15", "v01", "v03", "v04", "v05",
                                        "t03", "t06"}
    assert sum(len(c["objetivos"]) for c in mitad) == 18
    assert {o["producto_id"] for c in mitad for o in c["objetivos"] if o["agotado"]} == {55, 57}
    assert {c["dificultad"] for c in mitad} == DIFICULTADES
    assert all(c["mitad"] is True for c in mitad)
