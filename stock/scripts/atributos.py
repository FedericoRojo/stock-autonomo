"""atributos.py — ¿qué tan bien saca un modelo tipo, marca, color y unidad?

    python -m scripts.atributos                                 NVIDIA, del caché
    python -m scripts.atributos --modo modulo --lote 1 --lote 5 --lote 10
    python -m scripts.atributos --modo nvidia --modo modulo --lote 10
    python -m scripts.atributos --refrescar                     vuelve a llamar (CUESTA)
    python -m scripts.atributos --modo modulo --lote 10 \n        --verdad scripts/verdad/20260923-104604-22f6a8.json     otra verdad

Es la medición de `app/facturas/enriquecer.py`: entra la `descripcion` tal cual la
devolvió el pipeline B —con sus truncamientos— y se compara lo que sale contra
`atributos_verdad.json`, al lado, o contra la que se pase con `--verdad` (las
de facturas enteras viven en `scripts/verdad/<id>.json`). Cada campo de la
verdad es una LISTA de valores aceptados (o `null` si el dato no está en el
texto), porque hay casos legítimamente ambiguos —cuerpo gris con tinta azul,
pack de 12 potes de 8 cc— y castigar una lectura razonable mediría el criterio
del anotador, no el modelo.

Dos modos, los dos por la API de NVIDIA y cada uno con su caché crudo:

    nvidia   un renglón por llamada. Es la primera corrida (nemotron contra
             gemma-4-31b); su caché está en `data/atributos/<modelo>/NN.json`.
    modulo   `app.facturas.enriquecer.enriquecer` tal cual, con el `--lote` que se pida.
             Su caché es el del módulo, `data/enriquecido/crudo/`. Así lo que
             se mide es exactamente lo que corre, no una copia.

Las reglas y los ejemplos del prompt vienen de `app.facturas.enriquecer` en los dos
casos: lo único propio del modo `nvidia` es el encuadre de un solo renglón.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.facturas.enriquecer import EJEMPLOS, EXTRA, MODELO_ENRIQUECER, REGLAS, UNIDADES, enriquecer, nulo
from app.base.entorno import DIR_DATOS
from api import extraer_json, get_client
from nucleo.texto import clave

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MODELOS_NVIDIA = ["nvidia/nemotron-3.5-lightning-30b-a3b", "google/gemma-4-31b-it"]
RUTA_VERDAD = Path(__file__).with_name("atributos_verdad.json")
DIR_CACHE = DIR_DATOS / "atributos"
CAMPOS = ["tipo", "marca", "color", "unidad"]


# --------------------------------------------------------------------------
# NVIDIA: un renglón por llamada
# --------------------------------------------------------------------------

ESQUEMA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string"},
        "marca": {"type": ["string", "null"]},
        "color": {"type": ["string", "null"]},
        "unidad": {
            "type": ["object", "null"],
            "properties": {
                "valor": {"type": "number"},
                "unidad": {"enum": ["ml", "cc", "g", "kg", "l", "m", "hojas", "u"]},
            },
            "required": ["valor", "unidad"],
        },
    },
    "required": ["tipo", "marca", "color", "unidad"],
}

SISTEMA = """Sos un catalogador de una librería argentina. Recibís la descripción \
de un producto tal como aparece en una factura de proveedor (mayúsculas, \
abreviada, a veces cortada al final) y devolvés SOLO un objeto JSON, sin texto \
antes ni después, con esta forma:

{"tipo": str, "marca": str|null, "color": str|null, "unidad": {"valor": número, "unidad": str}|null}

""" + REGLAS


def mensajes(descripcion: str) -> list[dict]:
    """Sistema + tres ejemplos resueltos como turnos previos + el producto."""
    msgs = [{"role": "system", "content": SISTEMA}]
    for entrada, salida in EJEMPLOS:
        msgs.append({"role": "user", "content": entrada})
        msgs.append({"role": "assistant", "content": json.dumps(salida, ensure_ascii=False)})
    msgs.append({"role": "user", "content": descripcion})
    return msgs


def ruta_cache(modelo: str, i: int, grupo: str = "") -> Path:
    """El caché va por posición en la verdad, así que otra verdad necesita su
    propia carpeta (`grupo`): si no, su renglón 3 leería el 3 de la otra."""
    return DIR_CACHE / modelo.replace("/", "_") / grupo / f"{i:02d}.json"


# Salida estructurada con el esquema de arriba. En NVIDIA `nvext.guided_json`
# da 400 ("unknown field") en los dos modelos; `response_format` sí se acepta.
FORMATO = {"type": "json_schema",
           "json_schema": {"name": "atributos", "schema": ESQUEMA, "strict": True}}

def pedir(modelo: str, i: int, descripcion: str, grupo: str = "", reintentos: int = 2) -> dict:
    """Una llamada, guardada cruda. Reintenta timeouts y 5xx, no los 4xx."""
    cliente = get_client().with_options(timeout=150, max_retries=0)
    error = None
    for intento in range(1, reintentos + 2):
        t0 = time.time()
        try:
            r = cliente.chat.completions.create(
                model=modelo, messages=mensajes(descripcion), temperature=0,
                max_tokens=300, response_format=FORMATO, extra_body=EXTRA.get(modelo))
        except Exception as e:
            error = f"{type(e).__name__}: {str(e)[:200]}"
            if re.search(r"Error code: 4\d\d", error):
                break
            continue
        sobre = {
            "modelo": modelo, "descripcion": descripcion, "modo": "json_schema",
            "intentos": intento, "latencia_s": round(time.time() - t0, 2),
            "crudo": r.choices[0].message.content,
            "tokens": r.usage.model_dump() if r.usage else None,
        }
        ruta = ruta_cache(modelo, i, grupo)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(sobre, ensure_ascii=False, indent=1), encoding="utf-8")
        return sobre
    return {"modelo": modelo, "descripcion": descripcion, "error": error, "intentos": intento}


def correr_nvidia(modelo: str, verdad: list[dict], refrescar: bool, grupo: str = "") -> dict:
    def uno(i: int) -> dict:
        ruta = ruta_cache(modelo, i, grupo)
        if ruta.exists() and not refrescar:
            return json.loads(ruta.read_text(encoding="utf-8"))
        sobre = pedir(modelo, i, verdad[i]["descripcion"], grupo)
        estado = f"{sobre['latencia_s']}s" if "crudo" in sobre else sobre["error"]
        print(f"  [nvidia {modelo.split('/')[-1]}] {i:02d} {estado}", flush=True)
        return sobre

    with ThreadPoolExecutor(3) as ex:
        sobres = list(ex.map(uno, range(len(verdad))))
    return {
        "preds": [extraer_json(s.get("crudo") or "", verbose=False) for s in sobres],
        "crudos": [s.get("crudo") or s.get("error") for s in sobres],
        "stats": {"llamadas": len(sobres), "reintentos_individuales": 0,
                  "latencia_s": round(sum(s.get("latencia_s", 0) for s in sobres), 2),
                  "tokens_salida": sum(s["tokens"]["completion_tokens"]
                                       for s in sobres if s.get("tokens"))},
        "avisos": [],
    }


# --------------------------------------------------------------------------
# El módulo, con el lote que se pida
# --------------------------------------------------------------------------

def correr_modulo(lote: int, verdad: list[dict], refrescar: bool) -> dict:
    t0 = time.time()
    res = enriquecer([v["descripcion"] for v in verdad], lote=lote, refrescar=refrescar)
    s = res["stats"]
    print(f"  [modulo lote {lote}] {s['llamadas']} llamadas ({s['llamadas_cache']} del caché), "
          f"{round(time.time() - t0, 1)} s", flush=True)
    return {"preds": res["renglones"], "crudos": [None] * len(verdad),
            "stats": s, "avisos": res["avisos"]}


# --------------------------------------------------------------------------
# La medición
# --------------------------------------------------------------------------

def acierta_texto(campo: str, pred, aceptados: list[str] | None) -> bool:
    if aceptados is None:
        return nulo(pred)
    if nulo(pred) or not isinstance(pred, str):
        return False
    p = clave(pred)
    if campo == "tipo":        # el núcleo alcanza: "tijera metálica" ⊇ "tijera"
        return any(clave(a) in p for a in aceptados)
    return p in {clave(a) for a in aceptados}


def acierta_unidad(pred, aceptados: list | None) -> bool:
    if not isinstance(pred, dict) or nulo(pred.get("unidad")) or nulo(pred.get("valor")):
        return aceptados is None and (nulo(pred) or isinstance(pred, dict))
    if aceptados is None:
        return False
    try:
        valor = float(str(pred["valor"]).replace(",", "."))
    except ValueError:
        return False
    unidad = UNIDADES.get(str(pred["unidad"]).strip().lower().rstrip("."))
    return any(valor == float(v) and unidad == u for v, u in aceptados)


def medir(preds: list[dict | None], verdad: list[dict]) -> list[dict]:
    filas = []
    for pred, v in zip(preds, verdad):
        ok = {c: False for c in CAMPOS}
        if pred is not None:
            for c in ("tipo", "marca", "color"):
                ok[c] = acierta_texto(c, pred.get(c), v[c])
            ok["unidad"] = acierta_unidad(pred.get("unidad"), v["unidad"])
        filas.append({"descripcion": v["descripcion"], "pred": pred, "ok": ok,
                      "json_ok": pred is not None})
    return filas


def fmt_unidad(u) -> str:
    if isinstance(u, dict):
        return f"{u.get('valor')} {u.get('unidad')}"
    return "null" if u is None else str(u)


def fmt_verdad(v, campo: str) -> str:
    if v[campo] is None:
        return "null"
    if campo == "unidad":
        return " | ".join(f"{a} {b}" for a, b in v[campo])
    return " | ".join(v[campo])


def informe(corridas: dict[str, dict], verdad: list[dict]) -> None:
    n = len(verdad)
    print("\n## Resumen\n")
    print("| corrida | con respuesta | tipo | marca | color | unidad | 4/4 "
          "| llamadas | reintentos de a uno | latencia total | tokens salida |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for nombre, c in corridas.items():
        filas, s = c["filas"], c["stats"]
        acc = {k: sum(f["ok"][k] for f in filas) for k in CAMPOS}
        todos = sum(all(f["ok"].values()) for f in filas)
        print(f"| {nombre} | {sum(f['json_ok'] for f in filas)}/{n} | "
              + " | ".join(f"{acc[k]}/{n}" for k in CAMPOS)
              + f" | {todos}/{n} | {s['llamadas']} | {s['reintentos_individuales']}"
              f" | {s['latencia_s']} s | {s['tokens_salida']} |")

    for nombre, c in corridas.items():
        print(f"\n## {nombre}\n")
        print("| # | descripción | tipo | marca | color | unidad |")
        print("|---|---|---|---|---|---|")
        for i, (f, v, crudo) in enumerate(zip(c["filas"], verdad, c["crudos"])):
            p = f["pred"] or {}
            celdas = []
            for k in CAMPOS:
                valor = fmt_unidad(p.get("unidad")) if k == "unidad" else str(p.get(k))
                marca = "✓" if f["ok"][k] else f"✗ (esp. {fmt_verdad(v, k)})"
                celdas.append(f"{valor} {marca}")
            if not f["json_ok"]:
                celdas = ["sin respuesta: " + repr((crudo or "")[:60])] + [""] * 3
            print(f"| {i:02d} | {v['descripcion']} | " + " | ".join(celdas) + " |")
        for a in c["avisos"]:
            print(f"- aviso: {a}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modo", action="append", choices=["nvidia", "modulo"],
                    help="repetible; default: nvidia")
    ap.add_argument("-m", "--modelo", action="append",
                    help="modelos de NVIDIA, repetible; default: MODELOS_NVIDIA")
    ap.add_argument("--lote", type=int, action="append",
                    help="tamaños de lote para modulo, repetible; default: 1")
    ap.add_argument("--verdad", type=Path, default=RUTA_VERDAD,
                    help="el .json contra el que se mide; default: atributos_verdad.json")
    ap.add_argument("--refrescar", action="store_true", help="ignora el caché y llama a la API")
    args = ap.parse_args()

    verdad = json.loads(args.verdad.read_text(encoding="utf-8"))
    otra = args.verdad.resolve() != RUTA_VERDAD.resolve()
    grupo = args.verdad.stem if otra else ""
    corridas: dict[str, dict] = {}
    for modo in args.modo or ["nvidia"]:
        if modo == "nvidia":
            modelos = args.modelo or MODELOS_NVIDIA
            with ThreadPoolExecutor(len(modelos)) as ex:
                for m, c in zip(modelos, ex.map(
                        lambda m: correr_nvidia(m, verdad, args.refrescar, grupo), modelos)):
                    corridas[f"nvidia · {m.split('/')[-1]}"] = c
        else:
            # En serie y no en paralelo: la latencia de cada lote tiene que
            # poder compararse sin que los otros la inflen.
            for lote in args.lote or [1]:
                corridas[f"modulo · {MODELO_ENRIQUECER.split('/')[-1]} · lote {lote}"] = \
                    correr_modulo(lote, verdad, args.refrescar)
    for c in corridas.values():
        c["filas"] = medir(c["preds"], verdad)
    informe(corridas, verdad)

    # Respuesta y verdad lado a lado, con los campos errados primero: es lo que
    # se abre para ver EN QUÉ le erró cada corrida sin cruzar archivos a mano.
    salida = DIR_CACHE / (f"resultados_{grupo}.json" if otra else "resultados.json")
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps(
        {nombre: {"stats": c["stats"], "avisos": c["avisos"], "renglones": [
            {"fila": i, "descripcion": f["descripcion"],
             "errados": [k for k in CAMPOS if not f["ok"][k]],
             "respuesta": f["pred"],
             "esperado": {k: v[k] for k in CAMPOS},
             "json_ok": f["json_ok"],
             "crudo": crudo}
            for i, (f, v, crudo) in enumerate(zip(c["filas"], verdad, c["crudos"]))]}
         for nombre, c in corridas.items()}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n(detalle en {salida})")


if __name__ == "__main__":
    main()
