"""Fase 1 · Paso 1 · Trae el material del cliente a la campaña y lo inventaría. Es idempotente.

  python ingesta.py --cliente Clientes/acme --campaña demo --desde "/ruta/material"
  python ingesta.py --cliente Clientes/acme --campaña demo --desde "/ruta/material" --mover
  python ingesta.py --cliente Clientes/acme --campaña demo          (solo inventario de lo que ya hay en entrada/)

--desde: copia (por defecto) o mueve (--mover) el material a campañas/<campaña>/entrada/. Nunca sobrescribe: si el
  nombre ya existe con otro contenido añade -2, -3… Si el mismo contenido ya está, no copia nada.
Escribe trabajo/inventario.json y, para cada video único, trabajo/proxies/<id>.mp4 (H.264, 540 px en el lado corto).
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import os
import re
import shutil

import _kit as k


def traer(desde, entrada, mover):
    """Copia o mueve los archivos de «desde» a «entrada». Devuelve (nuevos, ya_estaban)."""
    origen = os.path.abspath(os.path.expanduser(desde))
    if not os.path.exists(origen):
        raise SystemExit(f"No existe la carpeta de origen: {origen}")
    if os.path.isfile(origen):
        pares = [(origen, os.path.basename(origen))]
    else:
        pares = []
        for raiz, carpetas, ficheros in os.walk(origen):
            carpetas[:] = sorted(c for c in carpetas if not c.startswith("."))
            for f in sorted(ficheros):
                if not f.startswith("."):
                    ruta = os.path.join(raiz, f)
                    pares.append((ruta, os.path.relpath(ruta, origen)))
    nuevos = ya = 0
    for src, rel in pares:
        if os.path.abspath(src).startswith(entrada + os.sep):
            continue  # ya está dentro de entrada/
        h = k.sha1_de(src)
        base, ext = os.path.splitext(os.path.join(entrada, rel))
        n = 1
        while True:
            dst = base + (f"-{n}" if n > 1 else "") + ext
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                (shutil.move if mover else shutil.copy2)(src, dst)
                nuevos += 1
                break
            if k.sha1_de(dst) == h:
                ya += 1
                break
            n += 1
    return nuevos, ya


def volumen_medio(ruta):
    """Nivel medio del audio en dB (ffmpeg volumedetect). None si no se puede medir."""
    try:
        r = k.ejecutar(["ffmpeg", "-hide_banner", "-nostats", "-i", ruta, "-map", "0:a:0", "-vn", "-af", "volumedetect",
                        "-f", "null", "-"])
    except RuntimeError:
        return None
    m = re.search(r"mean_volume: (-?[0-9.]+) dB", r.stderr)
    return float(m.group(1)) if m else None


def clasificar(ruta, rel):
    """Un registro del inventario para un archivo: tipo, tiempos, tamaño, orientación, audio, hash…"""
    ext = os.path.splitext(ruta)[1].lower()
    try:
        m = k.info_medio(ruta)
    except (RuntimeError, ValueError):
        m = None
    if ext in k.EXT_IMAGEN:
        tipo = "imagen"
    elif m and m["ancho"] and (ext in k.EXT_VIDEO or (m["duracion_s"] or 0) > 0.1):
        tipo = "video"
    elif m and m["tiene_audio"]:
        tipo = "audio"
    else:
        tipo = "otro"
    sha1 = k.sha1_de(ruta)
    rec = {"id": sha1[:10], "sha1": sha1, "ruta": rel.replace(os.sep, "/"), "tipo": tipo,
           "tamaño_bytes": os.path.getsize(ruta)}
    if m and tipo in ("video", "audio", "imagen"):
        for campo in ("duracion_s", "ancho", "alto", "fps", "rotacion", "codec_video", "codec_audio", "tiene_audio",
                      "fecha_creacion"):
            rec[campo] = m.get(campo)
    rec["orientacion"] = k.orientacion(rec.get("ancho"), rec.get("alto")) if tipo in ("video", "imagen") else None
    rec["volumen_medio_db"] = volumen_medio(ruta) if tipo in ("video", "audio") and rec.get("tiene_audio") else None
    return rec


def hacer_proxy(origen, destino):
    """Proxy H.264 de 540 px en el lado corto, CRF 28, con audio AAC. Se escribe en un temporal y luego se renombra."""
    tmp = destino + ".parcial.mp4"
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", origen, "-map", "0:v:0", "-map", "0:a:0?",
                "-vf", "scale='if(gt(iw,ih),-2,540)':'if(gt(iw,ih),540,-2)'", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp])
    os.replace(tmp, destino)


def inventariar(r, con_proxies):
    recs = []
    for raiz, carpetas, ficheros in os.walk(r.entrada):
        carpetas[:] = sorted(c for c in carpetas if not c.startswith("."))
        for f in sorted(ficheros):
            if not f.startswith("."):
                ruta = os.path.join(raiz, f)
                print(f"  analizando {os.path.relpath(ruta, r.entrada)}", flush=True)
                recs.append(clasificar(ruta, os.path.relpath(ruta, r.entrada)))
    recs.sort(key=lambda x: x["ruta"])

    unicos, duplicados, vistos = [], [], {}
    for rec in recs:
        if rec["sha1"] in vistos:
            duplicados.append({"id": rec["id"], "ruta": rec["ruta"], "copia_de": vistos[rec["sha1"]]})
            continue
        vistos[rec["sha1"]] = rec["ruta"]
        unicos.append(rec)

    for rec in unicos:
        destino = os.path.join(r.proxies, rec["id"] + ".mp4")
        if rec["tipo"] == "video" and con_proxies and not os.path.isfile(destino):
            print(f"  proxy de {rec['ruta']}…", flush=True)
            try:
                hacer_proxy(os.path.join(r.entrada, rec["ruta"]), destino)
            except RuntimeError as e:
                print(f"  aviso: no pude hacer el proxy de {rec['ruta']}: {e}")
        rec["proxy"] = f"proxies/{rec['id']}.mp4" if os.path.isfile(destino) else None
    return unicos, duplicados


def imprimir(r, unicos, duplicados):
    print(f"\nInventario de «{r.campana}»: {len(unicos)} archivos únicos, {len(duplicados)} duplicados")
    print(f"{'id':<12}{'tipo':<8}{'duración':>10}  {'resolución':<11}{'orientación':<12}{'audio':<7}ruta")
    for x in unicos:
        dur = f"{x['duracion_s']:.1f} s" if x.get("duracion_s") else "—"
        res = f"{x['ancho']}×{x['alto']}" if x.get("ancho") else "—"
        audio = "sí" if x.get("tiene_audio") else "no"
        print(f"{x['id']:<12}{x['tipo']:<8}{dur:>10}  {res:<11}{(x.get('orientacion') or '—'):<12}{audio:<7}{x['ruta']}")
    for d in duplicados:
        print(f"  duplicado exacto: {d['ruta']} = {d['copia_de']}")
    print(f"→ {r.inventario}")


def main():
    ap = argparse.ArgumentParser(description="Trae, clasifica e inventaría el material de un cliente.")
    ap.add_argument("--cliente", required=True, help="carpeta del cliente, p. ej. Clientes/acme")
    ap.add_argument("--campaña", required=True, help="nombre de la campaña, p. ej. demo")
    ap.add_argument("--desde", action="append", default=[], help="carpeta o archivo con el material (se puede repetir)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--copiar", action="store_true", help="copiar el material (por defecto)")
    g.add_argument("--mover", action="store_true", help="mover el material en vez de copiarlo")
    ap.add_argument("--sin-proxies", action="store_true", help="no crear los proxies de los videos")
    a = ap.parse_args()

    r = k.Rutas(a.cliente, a.campaña)
    for carpeta in (r.marca, r.banco, r.hojas_banco, r.entrada, r.proxies, r.transcripciones, r.segmentos):
        os.makedirs(carpeta, exist_ok=True)
    for desde in a.desde:
        nuevos, ya = traer(desde, r.entrada, a.mover)
        print(f"Desde {desde}: {nuevos} archivos nuevos, {ya} ya estaban en entrada/")

    unicos, duplicados = inventariar(r, not a.sin_proxies)
    resumen = {"archivos_unicos": len(unicos), "duplicados": len(duplicados)}
    resumen.update({t: sum(1 for x in unicos if x["tipo"] == t) for t in ("video", "audio", "imagen", "otro")})
    k.guardar_json(r.inventario, {"cliente": r.nombre_cliente, "campaña": r.campana, "resumen": resumen,
                                  "archivos": unicos, "duplicados": duplicados})
    imprimir(r, unicos, duplicados)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
