"""Fase 1 · Pasos 4 a 8 · Corta los videos en segmentos, mide su calidad, saca hojas para mirarlas y fusiona el catálogo.

  python catalogar.py analizar  --cliente C --campaña N [--ids ID ...] [--umbral 0.3] [--min-seg 1.0] [--modelo turbo]
  python catalogar.py pendientes --cliente C --campaña N
  python catalogar.py fusionar  --cliente C --campaña N
  python catalogar.py buscar "consulta" --cliente C [--min-calidad 0.0] [--orientacion vertical] [--max 20]

analizar: por cada video (usa el proxy si existe) detecta cortes de escena con ffmpeg, une los tramos de menos de
  --min-seg y parte los de más de 8 s en trozos de 4–6 s. Mide nitidez, exposición, estabilidad y saturación (numpy),
  asigna a cada segmento el texto hablado que cae en su rango, y escribe una hoja por video en banco/hojas/ para que
  Claude la mire con Read y rellene los campos semánticos de trabajo/segmentos/<video_id>.json.
pendientes: segmentos sin descripción y la hoja donde están.
fusionar: incorpora al banco/catalogo.json (por id, sin duplicar) los segmentos ya descritos y regenera catalogo.md.
buscar: búsqueda por palabras en el banco; penaliza los segmentos cuyo «no_es» coincide con la consulta.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import bisect
import glob
import io
import math
import os
import re
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import _kit as k

PESOS = {"nitidez": 0.35, "exposicion": 0.30, "estabilidad": 0.25, "saturacion": 0.10}
FILAS_POR_HOJA = 6
STOP = {"de", "la", "el", "los", "las", "un", "una", "y", "o", "en", "con", "para", "por", "a", "al", "del", "que", "es",
        "se", "su", "sus", "lo"}


def campos_semanticos(campana):
    """Campos que rellena Claude mirando la hoja. Se crean vacíos."""
    return {"descripcion": None, "objetos": [], "acciones": [], "lugar": None,
            "personas": {"cantidad": None, "rol": None, "a_camara": None}, "texto_en_pantalla": None,
            "es": [], "no_es": [], "plano": None, "movimiento_camara": None, "usable": None,
            "motivo_no_usable": None, "mejor_momento": None, "etiquetas": [],
            "relevancia": {campana: {"puntuacion": None, "motivo": None}}}


CAMPOS_HUMANOS = list(campos_semanticos("x").keys())


def clamp(x):
    return max(0.0, min(1.0, float(x)))


# --- Cortes y tramos ------------------------------------------------------------------------------------------------

def cortes_de_escena(origen, umbral):
    r = k.ejecutar(["ffmpeg", "-hide_banner", "-nostats", "-i", origen, "-an",
                    "-vf", f"select='gt(scene,{umbral})',showinfo", "-f", "null", "-"])
    return [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr)]


def trocear(cortes, dur, min_seg):
    """Tramos [inicio, fin] en segundos: une los cortos y parte los de más de 8 s en trozos de 4–6 s."""
    bordes = [0.0] + sorted(c for c in cortes if 0.05 < c < dur - 0.05) + [dur]
    tramos = [[a, b] for a, b in zip(bordes, bordes[1:]) if b - a > 0.01]
    unidos = []
    for t0, t1 in tramos:
        if unidos and (t1 - t0 < min_seg or unidos[-1][1] - unidos[-1][0] < min_seg):
            unidos[-1][1] = t1
        else:
            unidos.append([t0, t1])
    salida = []
    for t0, t1 in unidos:
        d = t1 - t0
        if d > 8:
            n = max(2, round(d / 5))
            paso = d / n
            salida += [[t0 + i * paso, t0 + (i + 1) * paso] for i in range(n)]
        else:
            salida.append([t0, t1])
    return [[round(a, 3), round(b, 3)] for a, b in salida]


# --- Métricas de calidad --------------------------------------------------------------------------------------------

def medir(origen, dur, w, h, tramos):
    """Lee el video una sola vez (muestreo de 1 a 4 fps, 320 px) y acumula las métricas de cada tramo."""
    fps = min(4.0, max(1.0, 2000.0 / max(dur, 1.0)))
    W = 320
    H = max(2, int(round(W * h / w / 2)) * 2)
    cmd = ["ffmpeg", "-v", "error", "-i", origen, "-map", "0:v:0", "-vf", f"fps={fps:.4f},scale={W}:{H}",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    tam = W * H * 3
    acc = [{"n": 0, "nit": 0.0, "luma": 0.0, "clip": 0.0, "sat": 0.0, "dif": 0.0, "ndif": 0} for _ in tramos]
    inicios = [t[0] for t in tramos]
    previo, seg_previo, i = None, None, 0
    pesos_gris = np.array([0.299, 0.587, 0.114], np.float32)
    while True:
        buf = p.stdout.read(tam)
        if len(buf) < tam:
            break
        t = i / fps
        i += 1
        j = min(max(bisect.bisect_right(inicios, t + 1e-6) - 1, 0), len(tramos) - 1)
        rgb = np.frombuffer(buf, np.uint8).reshape(H, W, 3).astype(np.float32)
        g = rgb @ pesos_gris
        lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]   # laplaciano
        mx, mn = rgb.max(axis=2), rgb.min(axis=2)
        sat = float(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0).mean())
        a = acc[j]
        a["n"] += 1
        a["nit"] += float(lap.var())
        a["luma"] += float(g.mean())
        a["clip"] += float(((g <= 8) | (g >= 247)).mean())
        a["sat"] += sat
        if previo is not None and seg_previo == j:
            a["dif"] += float(np.abs(g - previo).mean())
            a["ndif"] += 1
        previo, seg_previo = g, j
    p.stdout.close()
    p.wait()
    if p.returncode:
        raise RuntimeError(f"ffmpeg no pudo leer los fotogramas de {origen}")
    return acc


def metricas(a):
    if not a["n"]:
        return None
    nit = a["nit"] / a["n"]
    luma = a["luma"] / a["n"]
    clip = 100 * a["clip"] / a["n"]
    sat = a["sat"] / a["n"]
    dif = a["dif"] / a["ndif"] if a["ndif"] else None
    n_nit = clamp(math.log10(1 + max(nit, 0)) / 3)                      # varianza del laplaciano en escala log
    expo = clamp(1 - abs(luma - 127) / 127) * clamp(1 - clip / 10)       # luma cerca de medio y poco recorte
    estab = clamp(1 - dif / 40) if dif is not None else None           # poco cambio entre fotogramas
    satn = clamp(1 - abs(sat - 0.4) / 0.4)                               # saturación cerca de 0,4
    partes = {"nitidez": n_nit, "exposicion": expo, "estabilidad": estab, "saturacion": satn}
    usados = {c: v for c, v in partes.items() if v is not None}
    punt = sum(v * PESOS[c] for c, v in usados.items()) / sum(PESOS[c] for c in usados)
    return {"nitidez": round(n_nit, 3), "exposicion": round(expo, 3),
            "estabilidad": round(estab, 3) if estab is not None else None, "saturacion": round(satn, 3),
            "puntuacion_tecnica": round(punt, 3),
            "medidas": {"laplaciano_varianza": round(nit, 1), "luma_media": round(luma, 1),
                        "recortado_pct": round(clip, 2),
                        "diferencia_media_fotogramas": round(dif, 2) if dif is not None else None,
                        "saturacion_media": round(sat, 3)},
            "nota_visual": None}


def habla_en(palabras, t0, t1):
    return " ".join(p["w"] for p in palabras if t0 <= p["inicio"] < t1)


# --- Imágenes: fotogramas y hojas -----------------------------------------------------------------------------------

def tam_miniatura(w, h):
    if h > w:
        return max(2, int(round(480 * w / h / 2)) * 2), 480
    return 430, max(2, int(round(430 * h / w / 2)) * 2)


def fotograma(origen, t, tw, th):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", origen, "-frames:v", "1",
                        "-vf", f"scale={tw}:{th}", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        return None
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def fuente(negrita, tam):
    candidatas = (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"] if negrita
                  else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf"])
    for c in candidatas:
        try:
            return ImageFont.truetype(c, tam)
        except OSError:
            pass
    return ImageFont.load_default(size=tam)


def pintar_hoja(filas, tw, th, salida):
    """filas: [(id, inicio, fin, [(t, imagen o None), ×3])]. Una fila por segmento: etiqueta con id e intervalo + 3 fotogramas."""
    LAB, PAD = 260, 6
    lienzo = Image.new("RGB", (PAD + LAB + PAD + 3 * (tw + PAD), PAD + len(filas) * (th + PAD)), (20, 20, 24))
    d = ImageDraw.Draw(lienzo)
    f_id, f_txt, f_t = fuente(True, 26), fuente(False, 22), fuente(False, 20)
    for n, (sid, t0, t1, frames) in enumerate(filas):
        y = PAD + n * (th + PAD)
        d.rectangle([PAD, y, PAD + LAB, y + th], fill=(45, 45, 55))
        d.text((PAD + 10, y + 12), sid, fill=(255, 255, 255), font=f_id)
        d.text((PAD + 10, y + 52), f"{t0:.2f} – {t1:.2f} s", fill=(255, 220, 120), font=f_txt)
        d.text((PAD + 10, y + 86), f"{t1 - t0:.1f} s · fila {n + 1}", fill=(200, 200, 200), font=f_txt)
        for c, (t, im) in enumerate(frames):
            x = PAD + LAB + PAD + c * (tw + PAD)
            if im is None:
                d.rectangle([x, y, x + tw, y + th], fill=(80, 40, 40))
                d.text((x + 10, y + 10), "sin imagen", fill=(255, 255, 255), font=f_txt)
            else:
                lienzo.paste(im, (x, y))
            d.rectangle([x, y, x + 120, y + 28], fill=(0, 0, 0))
            d.text((x + 6, y + 3), f"t={t:.2f} s", fill=(255, 220, 120), font=f_t)
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    lienzo.save(salida, quality=88)


# --- analizar -------------------------------------------------------------------------------------------------------

def analizar_video(v, r, a):
    origen = os.path.join(r.trabajo, v["proxy"]) if v.get("proxy") else os.path.join(r.entrada, v["ruta"])
    info = k.info_medio(origen)
    w, h, dur = info["ancho"], info["alto"], info["duracion_s"]
    cortes = cortes_de_escena(origen, a.umbral)
    tramos = trocear(cortes, dur, a.min_seg)
    print(f"\n{v['ruta']}: {dur:.1f} s · {len(cortes)} cortes → {len(tramos)} segmentos", flush=True)
    acc = medir(origen, dur, w, h, tramos)

    palabras = []
    if v.get("tiene_audio"):
        tr = k.transcribir_medio(origen, os.path.join(r.transcripciones, v["id"] + ".json"), v["id"], v["ruta"], dur,
                                 a.modelo)
        palabras = tr["palabras"]

    archivo_json = os.path.join(r.segmentos, v["id"] + ".json")
    previos = {s["id"]: s for s in (k.leer_json(archivo_json, {}) or {}).get("segmentos", [])}
    tw, th = tam_miniatura(w, h)
    segs, filas = [], []
    for idx, (t0, t1) in enumerate(tramos):
        sid = f"{v['id']}-s{idx + 1:02d}"
        tiempos = [t0 + (t1 - t0) * p for p in (0.25, 0.5, 0.75)]
        imgs = [fotograma(origen, t, tw, th) for t in tiempos]
        ruta_mini = os.path.join(r.segmentos, sid + ".jpg")
        if imgs[1] is not None:
            os.makedirs(r.segmentos, exist_ok=True)
            imgs[1].save(ruta_mini, quality=90)
        seg = {"id": sid, "video_id": v["id"], "archivo": os.path.basename(v["ruta"]), "ruta": v["ruta"],
               "campaña_origen": r.campana, "inicio": t0, "fin": t1, "duracion": round(t1 - t0, 3),
               "orientacion": v.get("orientacion")}
        seg.update(campos_semanticos(r.campana))
        previo = previos.get(sid)
        if previo and abs(previo["inicio"] - t0) < 0.05 and abs(previo["fin"] - t1) < 0.05:
            for c in CAMPOS_HUMANOS:
                if c in previo:
                    seg[c] = previo[c]
            seg["relevancia"].setdefault(r.campana, {"puntuacion": None, "motivo": None})
        elif previo and previo.get("descripcion"):
            print(f"  aviso: {sid} cambió de tiempos; su descripción anterior hay que revisarla")
        seg["habla"] = habla_en(palabras, t0, t1)
        seg["calidad"] = metricas(acc[idx])
        if previo and previo.get("calidad") and seg["calidad"]:
            seg["calidad"]["nota_visual"] = previo["calidad"].get("nota_visual")
        seg["miniatura"] = r.rel(ruta_mini) if imgs[1] is not None else None
        segs.append(seg)
        filas.append((sid, t0, t1, list(zip(tiempos, imgs))))

    paginas = [filas[i:i + FILAS_POR_HOJA] for i in range(0, len(filas), FILAS_POR_HOJA)]
    rutas_hoja = []
    for n, pagina in enumerate(paginas, 1):
        nombre = f"{v['id']}.jpg" if len(paginas) == 1 else f"{v['id']}-p{n}.jpg"
        rutas_hoja.append(os.path.join(r.hojas_banco, nombre))
        pintar_hoja(pagina, tw, th, rutas_hoja[-1])
    for g, seg in enumerate(segs):
        seg["hoja"] = r.rel(rutas_hoja[g // FILAS_POR_HOJA])
        seg["fila"] = g % FILAS_POR_HOJA + 1

    k.guardar_json(archivo_json, {"video_id": v["id"], "archivo": os.path.basename(v["ruta"]), "ruta": v["ruta"],
                                  "campaña_origen": r.campana, "orientacion": v.get("orientacion"),
                                  "duracion_s": dur, "umbral": a.umbral, "min_seg": a.min_seg, "segmentos": segs})
    for seg in segs:
        pt = (seg["calidad"] or {}).get("puntuacion_tecnica")
        print(f"  {seg['id']}  {seg['inicio']:6.2f}–{seg['fin']:6.2f} s  técnica {pt}  hoja {seg['hoja']} fila {seg['fila']}")


def cmd_analizar(a, r):
    inv = k.cargar_inventario(r)
    ids = set(a.ids)
    videos = [x for x in inv["archivos"] if x["tipo"] == "video" and (not ids or x["id"] in ids)]
    if not videos:
        print("No hay videos que analizar (¿el inventario tiene videos y los ids son correctos?).")
        return 0
    for v in videos:
        analizar_video(v, r, a)
    print(f"\nHojas en {r.hojas_banco}. Ábrelas con Read y rellena los campos de trabajo/segmentos/<video_id>.json.")
    return 0


# --- pendientes -----------------------------------------------------------------------------------------------------

def cargar_segmentos_campana(r):
    for ruta in sorted(glob.glob(os.path.join(r.segmentos, "*.json"))):
        data = k.leer_json(ruta, {})
        for s in data.get("segmentos", []):
            yield ruta, data, s


def cmd_pendientes(a, r):
    total = pend = 0
    for ruta, data, s in cargar_segmentos_campana(r):
        total += 1
        if s.get("descripcion"):
            continue
        pend += 1
        print(f"{s['id']}  {s['inicio']:.2f}–{s['fin']:.2f} s  hoja: {s.get('hoja')}  fila {s.get('fila')}  json: {r.rel(ruta)}")
    print(f"\nPendientes: {pend} de {total} segmentos.")
    return 0


# --- fusionar -------------------------------------------------------------------------------------------------------

def fusionar_relevancia(antigua, nueva):
    out = dict(antigua or {})
    for c, val in (nueva or {}).items():
        if val.get("puntuacion") is not None or c not in out:
            out[c] = val
    return out


def cmd_fusionar(a, r):
    inv = k.cargar_inventario(r)
    por_id = {x["id"]: x for x in inv["archivos"]}
    cat = k.leer_json(r.catalogo_json, {"version": 1, "videos": [], "segmentos": []})
    videos = {v["id"]: v for v in cat["videos"]}
    segs = {s["id"]: s for s in cat["segmentos"]}
    pendientes, fusionados, videos_tocados = [], 0, set()
    for ruta, data, s in cargar_segmentos_campana(r):
        if not (s.get("descripcion") or "").strip():
            pendientes.append(s["id"])
            continue
        previo = segs.get(s["id"])
        nuevo = {c: s.get(c) for c in ("id", "video_id", "archivo", "inicio", "fin", "duracion", "orientacion",
                                       "descripcion", "objetos", "acciones", "lugar", "personas", "texto_en_pantalla",
                                       "habla", "es", "no_es", "plano", "movimiento_camara", "calidad", "usable",
                                       "motivo_no_usable", "mejor_momento", "etiquetas", "miniatura")}
        nuevo["campañas"] = sorted(set((previo or {}).get("campañas", [])) | {r.campana})
        nuevo["origen"] = (previo or {}).get("origen") or {"campaña": r.campana, "ruta": r.rel(os.path.join(r.entrada, s["ruta"]))}
        nuevo["relevancia"] = fusionar_relevancia((previo or {}).get("relevancia"), s.get("relevancia"))
        segs[s["id"]] = nuevo
        fusionados += 1
        videos_tocados.add(s["video_id"])

    for vid in videos_tocados:
        x = por_id.get(vid)
        if not x:
            continue
        previo = videos.get(vid, {})
        videos[vid] = {"id": vid, "archivo": os.path.basename(x["ruta"]), "ruta": r.rel(os.path.join(r.entrada, x["ruta"])),
                       "campañas": sorted(set(previo.get("campañas", [])) | {r.campana}),
                       "duracion_s": x.get("duracion_s"), "ancho": x.get("ancho"), "alto": x.get("alto"),
                       "orientacion": x.get("orientacion"), "tiene_audio": x.get("tiene_audio"),
                       "proxy": r.rel(os.path.join(r.trabajo, x["proxy"])) if x.get("proxy") else None}

    cat = {"version": 1, "videos": [videos[i] for i in sorted(videos)],
           "segmentos": [segs[i] for i in sorted(segs)]}
    k.guardar_json(r.catalogo_json, cat)
    escribir_md(r, cat)
    print(f"Fusionados {fusionados} segmentos descritos. Catálogo: {len(cat['segmentos'])} segmentos, {len(cat['videos'])} videos.")
    print(f"→ {r.catalogo_json}\n→ {r.catalogo_md}")
    if pendientes:
        print(f"Pendientes (sin descripción, no se fusionan): {', '.join(pendientes)}")
    return 0


def escribir_md(r, cat):
    n_por_video = {}
    for s in cat["segmentos"]:
        n_por_video[s["video_id"]] = n_por_video.get(s["video_id"], 0) + 1
    L = [f"# Catálogo del banco · {r.nombre_cliente}", "",
         f"{len(cat['videos'])} videos y {len(cat['segmentos'])} segmentos descritos. Se actualiza con fusionar.", "",
         "## Videos", "",
         "| Archivo | Id | Duración | Orientación | Audio | Campañas | Segmentos |",
         "|---|---|---|---|---|---|---|"]
    for v in cat["videos"]:
        dur = f"{v['duracion_s']:.1f} s" if v.get("duracion_s") else "—"
        L.append(f"| {v['archivo']} | {v['id']} | {dur} | {v.get('orientacion') or '—'} | "
                 f"{'sí' if v.get('tiene_audio') else 'no'} | {', '.join(v['campañas'])} | {n_por_video.get(v['id'], 0)} |")
    L += ["", "## Segmentos", ""]
    for s in sorted(cat["segmentos"], key=lambda x: (x["archivo"], x["inicio"])):
        cal = s.get("calidad") or {}
        L += [f"### {s['id']} · {s['archivo']} · {s['inicio']:.2f}–{s['fin']:.2f} s", "",
              f"- **Qué es:** {s.get('descripcion') or '—'}",
              f"- **Es:** {'; '.join(s.get('es') or []) or '—'}",
              f"- **NO es:** {'; '.join(s.get('no_es') or []) or '—'}",
              f"- **Objetos:** {', '.join(s.get('objetos') or []) or '—'} · **Plano:** {s.get('plano') or '—'} · "
              f"**Cámara:** {s.get('movimiento_camara') or '—'}",
              f"- **Texto en pantalla:** {s.get('texto_en_pantalla') or '—'}",
              f"- **Habla:** {('«' + s['habla'] + '»') if s.get('habla') else '—'}",
              f"- **Calidad:** técnica {cal.get('puntuacion_tecnica', '—')} (nitidez {cal.get('nitidez', '—')}, "
              f"exposición {cal.get('exposicion', '—')}, estabilidad {cal.get('estabilidad', '—')}, "
              f"saturación {cal.get('saturacion', '—')})",
              f"- **Usable:** {'sí' if s.get('usable') else 'no' if s.get('usable') is False else '—'}"
              + (f" ({s['motivo_no_usable']})" if s.get("motivo_no_usable") else "")
              + (f" · **Mejor momento:** {s['mejor_momento']} s" if s.get("mejor_momento") is not None else ""),
              f"- **Etiquetas:** {', '.join(s.get('etiquetas') or []) or '—'}"]
        for c, rel in (s.get("relevancia") or {}).items():
            if rel.get("puntuacion") is not None:
                L.append(f"- **Relevancia en «{c}»:** {rel['puntuacion']} ({rel.get('motivo') or 'sin motivo'})")
        L += [f"- **Miniatura:** {s.get('miniatura') or '—'}", ""]
    with open(r.catalogo_md, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


# --- buscar ---------------------------------------------------------------------------------------------------------

def _palabras(texto):
    return set(k.normalizar(texto).replace(",", " ").replace(".", " ").split())


def _coincide(termino, palabras):
    """Coincidencia por palabra que tolera plurales y género (calentador ≈ calentadores), sin subcadenas (gas ≠ gasolina)."""
    raiz = termino[:-2] if len(termino) > 5 else termino
    return any(p == termino or (len(termino) > 5 and p.startswith(raiz) and len(p) - len(termino) <= 3) for p in palabras)


def tokens_consulta(consulta):
    return [t for t in k.normalizar(consulta).replace(",", " ").split() if len(t) > 1 and t not in STOP]


def buscar_en_catalogo(segmentos, consulta, orientacion=None, min_calidad=0.0):
    """Búsqueda por palabras sobre segmentos del banco. Devuelve [(puntuación, segmento, penalizado)], mejor primero.
    La usan «buscar» y guion.py (sugerir-clips), así la penalización de «NO es» es siempre la misma."""
    toks = tokens_consulta(consulta)
    resultados = []
    if not toks:
        return resultados
    for s in segmentos:
        if orientacion and s.get("orientacion") != orientacion:
            continue
        pt = (s.get("calidad") or {}).get("puntuacion_tecnica") or 0
        if pt < min_calidad:
            continue
        positivo = " ".join([s.get("descripcion") or "", " ".join(s.get("objetos") or []), " ".join(s.get("acciones") or []),
                             s.get("lugar") or "", s.get("texto_en_pantalla") or "", s.get("habla") or "",
                             " ".join(s.get("es") or []), " ".join(s.get("etiquetas") or [])])
        pos = _palabras(positivo)
        neg = _palabras(" ".join(s.get("no_es") or []))
        hits = [t for t in toks if _coincide(t, pos)]
        if not hits:
            continue
        # Penaliza solo si un término de la consulta está en «NO es» y no en lo que el segmento sí es:
        # «calentador gas» no penaliza un clip a gas con «NO es calentador eléctrico», pero sí uno eléctrico con «NO es a gas».
        penalizado = any(_coincide(t, neg) and not _coincide(t, pos) for t in toks)
        puntuacion = len(hits) / len(toks) * pt * (0.3 if penalizado else 1.0)
        resultados.append((puntuacion, s, penalizado))
    resultados.sort(key=lambda x: x[0], reverse=True)
    return resultados


def cmd_buscar(a, r):
    cat = k.leer_json(r.catalogo_json)
    if not cat or not cat.get("segmentos"):
        print("El banco está vacío. Fusiona antes con: catalogar.py fusionar")
        return 1
    if not tokens_consulta(a.consulta):
        print("La consulta no tiene palabras útiles.")
        return 1
    resultados = buscar_en_catalogo(cat["segmentos"], a.consulta, a.orientacion, a.min_calidad)
    if not resultados:
        print(f"Sin resultados para «{a.consulta}».")
        return 0
    for puntuacion, s, penalizado in resultados[:a.max]:
        marca = "  [penalizado: su «NO es» coincide]" if penalizado else ""
        print(f"{puntuacion:.2f}  {s['id']}  {s['inicio']:.2f}–{s['fin']:.2f} s  {s['archivo']}  ({s.get('orientacion') or '—'}){marca}")
        print(f"      {s.get('descripcion') or '—'}")
        print(f"      miniatura: {s.get('miniatura') or '—'}")
    return 0


# --- principal ------------------------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Segmentación, calidad, hojas y catálogo del material de un cliente.")
    sub = ap.add_subparsers(dest="orden", required=True)
    camp = argparse.ArgumentParser(add_help=False)
    camp.add_argument("--cliente", required=True)
    camp.add_argument("--campaña", required=True)

    an = sub.add_parser("analizar", parents=[camp], help="segmentar, medir y hacer las hojas")
    an.add_argument("--ids", nargs="*", default=[], help="ids de videos concretos (por defecto, todos)")
    an.add_argument("--umbral", type=float, default=0.3, help="sensibilidad de cortes de escena (0–1)")
    an.add_argument("--min-seg", type=float, default=1.0, help="tramos más cortos que esto se unen al anterior")
    an.add_argument("--modelo", default="turbo", help="modelo Whisper para el habla")
    sub.add_parser("pendientes", parents=[camp], help="segmentos sin descripción")
    sub.add_parser("fusionar", parents=[camp], help="incorporar lo descrito al banco")

    bu = sub.add_parser("buscar", help="buscar en el banco del cliente")
    bu.add_argument("consulta")
    bu.add_argument("--cliente", required=True)
    bu.add_argument("--min-calidad", type=float, default=0.0)
    bu.add_argument("--orientacion", choices=["vertical", "horizontal", "cuadrado"])
    bu.add_argument("--max", type=int, default=20)
    a = ap.parse_args()

    if a.orden == "buscar":
        return cmd_buscar(a, k.Rutas(a.cliente))
    r = k.Rutas(a.cliente, a.campaña)
    if a.orden == "analizar":
        return cmd_analizar(a, r)
    if a.orden == "pendientes":
        return cmd_pendientes(a, r)
    return cmd_fusionar(a, r)


if __name__ == "__main__":
    raise SystemExit(main())
