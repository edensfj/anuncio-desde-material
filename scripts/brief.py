"""Fase 1 · Pasos 2 y 3 · Transcribe el audio del cliente, crea la plantilla del brief y lo valida.

  python brief.py transcribir --cliente Clientes/acme --campaña demo [--ids ID ...] [--modelo turbo] [--rehacer]
  python brief.py plantilla   --cliente Clientes/acme --campaña demo [--forzar]
  python brief.py validar     --cliente Clientes/acme --campaña demo

transcribir: los audios del inventario y, además, los videos que indiques con --ids (su pista de audio).
  Guarda trabajo/transcripciones/<id>.json (segmentos y palabras con tiempos) y <id>.txt, y escribe brief-borrador.md
  con todas las transcripciones. Si una transcripción ya existe, no se repite (--rehacer la vuelve a hacer).
plantilla: crea brief.json vacío con la estructura de references/brief-esquema.json. No lo pisa salvo con --forzar.
validar: revisa brief.json. Lista los obligatorios vacíos o «desconocido» con la pregunta para el usuario.
  Sale con código 1 si falta algo obligatorio o hay valores no válidos.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import os

import _kit as k

ESQUEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "brief-esquema.json")


def vacio(v):
    if v is None:
        return True
    if isinstance(v, str):
        t = v.strip().lower()
        return t == "" or t.startswith("desconocid")
    if isinstance(v, dict):
        return all(vacio(x) for x in v.values())
    if isinstance(v, list):
        return all(vacio(x) for x in v)
    return False


def plantilla_de(esquema, cliente, campana):
    def de_spec(spec):
        t = spec.get("type")
        if t == "array":
            return []
        if t == "object":
            return {sub: de_spec(s) for sub, s in spec.get("properties", {}).items()}
        if t == "number":
            return None
        return ""

    datos = {campo: de_spec(spec) for campo, spec in esquema["properties"].items()}
    datos["cliente"] = cliente
    datos["campaña"] = campana
    return datos


def escribir_borrador(r, inv):
    lineas = [f"# Material del cliente · campaña «{r.campana}»", "",
              "Transcripciones de los audios (y de los videos pedidos). Extrae de aquí el encargo y escribe brief.json "
              "citando de dónde sale cada dato.", ""]
    sin = []
    for x in inv["archivos"]:
        t = k.leer_json(os.path.join(r.transcripciones, x["id"] + ".json"))
        if t is None:
            sin.append(x["ruta"])
            continue
        lineas += [f"## {x['ruta']}",
                   f"- id: {x['id']} · tipo: {x['tipo']} · duración: {k.fmt_seg(x.get('duracion_s'))}", "",
                   t["texto"] or "(sin voz)", ""]
    if sin:
        lineas += ["## Sin transcribir", ""] + [f"- {s}" for s in sin] + [""]
    os.makedirs(os.path.dirname(r.borrador), exist_ok=True)
    with open(r.borrador, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas))
    print(f"→ {r.borrador}")


def transcribir(a, r):
    inv = k.cargar_inventario(r)
    ids = set(a.ids)
    for i in sorted(ids - {x["id"] for x in inv["archivos"]}):
        print(f"Aviso: el id {i} no está en el inventario; lo ignoro.")
    elegidos = [x for x in inv["archivos"] if x["tipo"] == "audio" or (x["id"] in ids and x["tipo"] == "video")]
    if not elegidos:
        print("No hay audios que transcribir.")
    for x in elegidos:
        if x["tipo"] == "video" and not x.get("tiene_audio"):
            print(f"  {x['ruta']}: el video no tiene audio; lo salto.")
            continue
        salida = os.path.join(r.transcripciones, x["id"] + ".json")
        if a.rehacer:
            for f in (salida, os.path.splitext(salida)[0] + ".txt"):
                if os.path.isfile(f):
                    os.remove(f)
        if os.path.isfile(salida):
            print(f"  {x['ruta']}: ya transcrito (se reutiliza).")
            continue
        if x["tipo"] == "video" and x.get("proxy"):
            origen = os.path.join(r.trabajo, x["proxy"])
        else:
            origen = os.path.join(r.entrada, x["ruta"])
        k.transcribir_medio(origen, salida, x["id"], x["ruta"], x.get("duracion_s"), a.modelo)
    escribir_borrador(r, inv)
    return 0


def plantilla(a, r):
    if os.path.isfile(r.brief) and not a.forzar:
        print(f"Ya existe {r.brief}; no lo toco. Usa --forzar para crear una plantilla nueva.")
        return 0
    esquema = k.leer_json(ESQUEMA)
    os.makedirs(r.campana_dir, exist_ok=True)
    k.guardar_json(r.brief, plantilla_de(esquema, r.nombre_cliente, r.campana))
    print(f"Plantilla creada: {r.brief}\nRellénala con lo que dice el material, citando las fuentes en «fuentes».")
    return 0


def validar(a, r):
    esquema = k.leer_json(ESQUEMA)
    brief = k.leer_json(r.brief)
    if brief is None:
        print(f"No existe {r.brief}. Crea la plantilla con: brief.py plantilla")
        return 1
    faltan, errores = [], []
    for campo in esquema.get("required", []):
        if vacio(brief.get(campo)):
            faltan.append(campo)
    for campo, spec in esquema["properties"].items():
        v = brief.get(campo)
        if vacio(v):
            continue
        if spec.get("type") == "array" and "enum" in spec.get("items", {}):
            malos = [x for x in v if x not in spec["items"]["enum"]]
            if malos:
                errores.append(f"{campo}: valores no válidos {malos}; usa {spec['items']['enum']}")
        if spec.get("type") == "number" and not isinstance(v, (int, float)):
            errores.append(f"{campo}: debe ser un número")
    if faltan:
        print(f"Faltan {len(faltan)} campos obligatorios. Pregúntale al usuario:")
        for campo in faltan:
            print(f"  - {campo}: {esquema['properties'][campo].get('x-pregunta', '')}")
    for e in errores:
        print(f"Error: {e}")
    if not brief.get("fuentes"):
        print("Aviso: «fuentes» está vacío; cita de qué archivo y tiempo sale cada dato.")
    if not faltan and not errores:
        print("OK: los campos obligatorios están rellenados.")
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser(description="Transcripción del audio del cliente, plantilla y validación del brief.")
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--cliente", required=True)
    comun.add_argument("--campaña", required=True)
    sub = ap.add_subparsers(dest="orden", required=True)
    t = sub.add_parser("transcribir", parents=[comun], help="transcribir audios (y videos con --ids)")
    t.add_argument("--ids", nargs="*", default=[], help="ids de videos cuyo audio también se transcribe")
    t.add_argument("--modelo", default="turbo", help="turbo (por defecto) o carpeta de un modelo Whisper")
    t.add_argument("--rehacer", action="store_true", help="volver a transcribir aunque exista")
    p = sub.add_parser("plantilla", parents=[comun], help="crear brief.json vacío")
    p.add_argument("--forzar", action="store_true", help="sobrescribir un brief.json existente")
    sub.add_parser("validar", parents=[comun], help="validar brief.json")
    a = ap.parse_args()

    r = k.Rutas(a.cliente, a.campaña)
    if a.orden == "transcribir":
        return transcribir(a, r)
    if a.orden == "plantilla":
        return plantilla(a, r)
    return validar(a, r)


if __name__ == "__main__":
    raise SystemExit(main())
