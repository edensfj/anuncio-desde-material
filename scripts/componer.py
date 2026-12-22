"""Fase 3 · Montaje: línea de tiempo, clips, motion, voz, mezcla, exportación y control de calidad.

  python componer.py planear   --cliente C --campaña N [--formatos 9:16,1:1,4:5,16:9] [--musica auto|ninguna|RUTA]
                               [--subtitulos si|no] [--subtitulos-en-motion]
                               [--transicion fundido|corte|deslizar-izquierda|deslizar-arriba|zoom]
  python componer.py render    --cliente C --campaña N [--formato 9:16] [--borrador]
  python componer.py verificar --cliente C --campaña N [--formato 9:16] [--borrador]

planear: campañas/<C>/montaje/<f>/pieza.json, uno por formato (contrato: references/pieza-esquema.md).
render: intermedios en montaje/<f>/partes/ (con caché por hash); final en campañas/<C>/final/<C>-<f>.mp4.
  Con --borrador, a mitad de resolución y CRF 23, en montaje/<f>/borrador.mp4.
verificar: ffprobe, ebur128, blackdetect, freezedetect y la hoja montaje/<f>/revision.jpg. Sale con 1 si algo falla.

Si no existe scripts/motion.py, usa sustitutos (color sólido con texto; capa transparente) y lo avisa.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time

import _kit as k
import voz as vozmod

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.abspath(os.path.join(SCRIPTS, "..", ".."))
MOTION = os.path.join(SCRIPTS, "motion.py")
PLANTILLAS = os.path.join(SCRIPTS, "..", "plantillas")
MUSICA_CJS = os.path.join(SKILLS, "editar-reels-codex", "scripts", "musica.cjs")
FUENTE_RESPALDO = "/usr/share/fonts/noto/NotoSans-Regular.ttf"

FORMATOS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
ORIENTACION = {"9:16": "vertical", "4:5": "vertical", "1:1": "cuadrado", "16:9": "horizontal"}
ZONA = {"arriba": 0.10, "abajo": 0.18, "lados": 0.06}
FPS = 30
BARRIDO_MEDIO = 8 / FPS    # el barrido dura 16 fotogramas (0,53 s) centrados en el corte: 8 antes y 8 después
MOTION_TEXTO = {"titulos-escalonados", "palabra-clave", "lista-check", "cifra-oferta", "cta-final"}   # sin subtítulos debajo
TRANSICIONES = {"corte": 0.0, "fundido": 0.3, "deslizar-izquierda": 0.35, "deslizar-arriba": 0.35, "zoom": 0.35,
                "barrido": 0.35}
XFADE = {"fundido": "fade", "deslizar-izquierda": "slideleft", "deslizar-arriba": "slideup", "zoom": "zoomin",
         "barrido": "wipeleft"}
MIN_CARTELA = 1.3          # s de lectura por cartela
MIN_CTA = 2.5              # s mínimos de la pantalla final
MAX_RECORTE_PERDIDO = 0.60  # si el recorte perdería más de esto, relleno desenfocado
VELOCIDAD_MIN = 0.85       # por debajo de esta velocidad se encadena el siguiente clip
BAJO_VOZ_DB, DUCK_DB = 24, 3
PRESET_PARTE, CRF_PARTE = "veryfast", 18
PRESET_FINAL, CRF_FINAL = "medium", 18
PRESET_BORRADOR, CRF_BORRADOR = "veryfast", 23
AVISOS = []
_motion_aviso = [False]


def aviso(texto):
    AVISOS.append(texto)
    print(f"Aviso: {texto}")


def r3(x):
    """Tiempo en segundos con 6 decimales: los inicios y finales de la pieza son múltiplos de 1/30 s."""
    return round(float(x) + 0.0, 6)


def slug(f):
    return f.replace(":", "x")


def dims(f, borrador=False):
    w, h = FORMATOS[f]
    if borrador:
        w, h = 2 * round(w / 4), 2 * round(h / 4)
    return w, h


def fesc(s):
    """Escapa un valor de opción de filtro de ffmpeg (las rutas van en listas, no en shell)."""
    return (str(s).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")
            .replace("[", "\\[").replace("]", "\\]").replace(";", "\\;"))


def hash_def(d):
    return hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def leer_hash(ruta):
    if not os.path.isfile(ruta):
        return None
    with open(ruta, encoding="utf-8") as fh:
        return fh.read().strip()


def ruta_pieza(r, f):
    return os.path.join(r.campana_dir, "montaje", slug(f), "pieza.json")


def cargar_pieza(r, f):
    p = ruta_pieza(r, f)
    d = k.leer_json(p)
    if d is None:
        raise SystemExit(f"No existe {p}. Ejecuta antes: componer.py planear --formatos {f}")
    return p, d


def tiene_voz(b):
    v = b.get("voz") or {}
    return (bool((b.get("locucion") or "").strip()) and isinstance(v.get("inicio"), (int, float))
            and isinstance(v.get("fin"), (int, float)) and v["fin"] > v["inicio"])


def motion_disponible():
    return os.path.isfile(MOTION)


def huella_motion(plantilla):
    """Huella del dibujo: cambia si cambian la plantilla, su núcleo, motion.py o render_motion.cjs (así la caché no
    reutiliza fotogramas viejos)."""
    if not motion_disponible():
        return "sustituto"
    h = hashlib.sha1()
    for ruta in (os.path.join(PLANTILLAS, plantilla + ".html"), os.path.join(PLANTILLAS, "nucleo.js"),
                 os.path.join(PLANTILLAS, "nucleo.css"), MOTION, os.path.join(SCRIPTS, "render_motion.cjs")):
        with open(ruta, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def aviso_motion_una_vez():
    if not _motion_aviso[0]:
        _motion_aviso[0] = True
        aviso("no existe scripts/motion.py: uso sustitutos (base: color sólido con texto; superior: capa transparente).")


# --- Línea de tiempo ------------------------------------------------------------------------------------------------

def tiempos_bloques(g, respetar_objetivo=True):
    """Línea de tiempo por fotogramas (múltiplos de 1/30 s). Cada bloque dura su voz (con la pausa hasta la
    siguiente toma) o su duración objetivo, con un mínimo para leer las cartelas. El barrido antes del cta
    no ocupa tiempo: es una franja de la capa superior centrada en el corte (ver planear)."""
    bl = g["bloques"]
    voz = [tiene_voz(b) for b in bl]
    out, S = [], 0
    for i, b in enumerate(bl):
        n = len(b.get("texto_pantalla") or [])
        minimo = MIN_CARTELA * n
        if b["rol"] == "cta":
            minimo = max(minimo, MIN_CTA)
        if voz[i]:
            a, fin = float(b["voz"]["inicio"]), float(b["voz"]["fin"])
            if i + 1 < len(bl) and voz[i + 1]:
                fin = max(fin, float(bl[i + 1]["voz"]["inicio"]))
            seg, dur = (a, fin), fin - a
        else:
            seg, dur = None, float(b.get("duracion_objetivo") or 0)
        if respetar_objetivo:  # el bloque dura al menos su objetivo: la imagen y la música siguen tras la voz
            minimo = max(minimo, float(b.get("duracion_objetivo") or 0))
        L = max(dur, minimo)
        if L <= 0:
            raise SystemExit(f"{b['id']}: el bloque no tiene duración.")
        N = math.ceil(L * FPS - 1e-6)  # redondeo hacia arriba: la voz nunca se corta
        out.append({"i": i, "id": b["id"], "rol": b["rol"], "visual": b.get("visual"), "inicio": r3(S / FPS),
                    "fin": r3((S + N) / FPS), "L": N / FPS, "voz": seg, "b": b})
        S += N
    return out, S / FPS


def toma_de_voz(r, g):
    """La toma más reciente cuyos inicios de bloque coinciden con los del guion (así no se confunde con una prueba)."""
    inicios = [float(b["voz"]["inicio"]) for b in g["bloques"] if tiene_voz(b)]
    if not inicios:
        return None
    vdir = os.path.join(r.campana_dir, "voz")
    nombres = sorted((n for n in os.listdir(vdir) if re.fullmatch(r"toma-\d+", n)), reverse=True) if os.path.isdir(vdir) else []
    for n in nombres:
        td = os.path.join(vdir, n)
        m = k.leer_json(os.path.join(td, "Montaje.json"))
        wav = os.path.join(td, "Locucion.wav")
        if not m or not os.path.isfile(wav):
            continue
        ini_toma = [float(x.get("inicio", -1)) for x in m.get("bloques", [])]
        if all(any(abs(i - x) < 0.02 for x in ini_toma) for i in inicios):
            return {"dir": td, "nombre": n, "wav": wav, "duracion": float((m.get("medidas") or {}).get("duracion_s") or 0)}
    raise SystemExit("No encuentro una toma de voz (voz/toma-NNN) que corresponda al guion. Repite voz.py locutar.")


def palabras_de_toma(toma):
    """Palabras con tiempos (archivo de la toma). Usa Locucion.json; si no existe, lo transcribe con el kit."""
    j = os.path.join(toma["dir"], "Locucion.json")
    d = k.leer_json(j)
    if d is None:
        d = k.transcribir_medio(toma["wav"], j, toma["nombre"], os.path.basename(toma["wav"]), toma["duracion"], modelo="turbo")
    if "palabras" in d:
        lista = [{"t0": float(w["inicio"]), "t1": float(w["fin"]), "texto": w["w"]} for w in d["palabras"]]
    else:
        lista = [{"t0": float(w["start"]), "t1": float(w["end"]), "texto": w["word"]} for w in d.get("words", [])]
    return [x for x in lista if x["texto"].strip()]


RE_UNIDAD_TELEFONO = re.compile(r"\+?\d+(?:[ \-]\d+)+")


def unidades_escritas(texto):
    """Unidades de subtítulo del texto escrito del guion: palabras, y un teléfono («+57 310 555 1234») como una sola unidad."""
    out = []
    for m in re.finditer(r"\+?\d+(?:[ \-]\d+)+|\S+", texto or ""):
        s = m.group(0)
        if RE_UNIDAD_TELEFONO.fullmatch(s) and len(re.sub(r"\D", "", s)) >= 6:
            out.append(s)
        else:
            out += s.split()
    return [u for u in out if re.search(r"\w", u)]


def unidades_asr(palabras):
    """Palabras de la transcripción agrupadas: los grupos numéricos seguidos («600» «-123456») forman una unidad."""
    out = []
    for w in palabras:
        t = str(w["texto"]).strip()
        if not t:
            continue
        num = re.fullmatch(r"[+\-]?\d+", t) is not None
        prev = out[-1] if out else None
        if num and prev and prev["num"]:
            digitos = len(re.sub(r"\D", "", prev["texto"] + t))
            if digitos >= 6 or t.startswith("-") or prev["texto"].startswith("+"):
                prev["texto"] = prev["texto"] + " " + t.lstrip("+-")
                prev["t1"] = float(w["t1"])
                continue
        out.append({"texto": t.lstrip("-") if num else t, "t0": float(w["t0"]), "t1": float(w["t1"]), "num": num})
    return out


def habladas(texto):
    """Palabras tal como se dicen (voz.expandir_locucion), normalizadas, con su número de letras."""
    out = []
    for w in vozmod.expandir_locucion(texto).split():
        c = re.sub(r"[\W_]", "", k.normalizar(w))
        if c:
            out.append((c, len(c)))
    return out


def alinear_subtitulos(bloques, palabras_asr, voz_segs):
    """Subtítulos con el texto escrito de la locución y los tiempos de la voz.

    Para cada bloque con voz: las unidades escritas y las palabras de la transcripción se pasan a su forma hablada
    (misma normalización en los dos lados) y se alinean con difflib. Cada unidad escrita emparejada toma el tramo de sus
    palabras habladas; las no emparejadas se reparten de forma proporcional a sus caracteres entre los anclajes vecinos.
    Devuelve ([{t0, t1, texto}] en tiempo de la pieza, {anclados, interpolados})."""
    segs = {s["bloque"]: s for s in voz_segs}
    salida, stats = [], {"anclados": 0, "interpolados": 0}
    for b in bloques:
        sg = segs.get(b["id"])
        unidades = unidades_escritas(b.get("locucion") or "")
        if not sg or not unidades:
            continue
        ini, fin = float(sg["archivo_inicio"]), float(sg["archivo_fin"])
        off = float(sg["pieza_inicio"]) - ini
        # palabras escritas en su forma hablada: (clave, unidad)
        hab_w = [(c, i) for i, u in enumerate(unidades) for c, _ in habladas(u)]
        # palabras de la transcripción en su forma hablada, con tiempo repartido por letras dentro de su unidad
        hab_a = []
        for u in unidades_asr([w for w in palabras_asr if ini - 0.05 <= w["t0"] < fin + 0.05]):
            pesos = habladas(u["texto"])
            total = sum(n for _, n in pesos) or 1
            t, dur = u["t0"], u["t1"] - u["t0"]
            for c, n in pesos:
                hab_a.append((c, t, t + dur * n / total))
                t += dur * n / total
        claves_w = [c for c, _ in hab_w]
        claves_a = [c for c, _, _ in hab_a]
        pares = []
        sm = difflib.SequenceMatcher(None, claves_w, claves_a, autojunk=False)
        usados = set()
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                pares += list(zip(range(i1, i2), range(j1, j2)))
                usados.update(range(j1, j2))
            elif tag == "replace":
                # variantes de deletreo parecidas («calentadro» / «calentador») también anclan
                for i in range(i1, i2):
                    mejor, mr = None, 0.8
                    for j in range(j1, j2):
                        if j in usados:
                            continue
                        r = difflib.SequenceMatcher(None, claves_w[i], claves_a[j]).ratio()
                        if r >= mr:
                            mejor, mr = j, r
                    if mejor is not None:
                        pares.append((i, mejor))
                        usados.add(mejor)
        ancla = {}
        for i, j in pares:
            ancla.setdefault(hab_w[i][1], []).append((hab_a[j][1], hab_a[j][2]))
        tiempos = [None] * len(unidades)
        for q, lst in ancla.items():
            tiempos[q] = (min(a for a, _ in lst), max(b for _, b in lst))
        # reparto proporcional entre anclajes; monotonía dentro del bloque
        prev_fin, q = ini, 0
        while q < len(unidades):
            if tiempos[q] is not None:
                t0, t1 = tiempos[q]
                t0 = max(t0, prev_fin)
                t1 = min(max(t1, t0 + 0.02), fin)
                tiempos[q] = (t0, max(t1, t0))
                prev_fin = tiempos[q][1]
                q += 1
                continue
            j = q
            while j < len(unidades) and tiempos[j] is None:
                j += 1
            derecha = tiempos[j][0] if j < len(unidades) else fin
            derecha = max(derecha, prev_fin)
            total_c = sum(len(unidades[x]) for x in range(q, j)) or 1
            t = prev_fin
            for x in range(q, j):
                d = (derecha - prev_fin) * len(unidades[x]) / total_c
                tiempos[x] = (t, t + d)
                t += d
            prev_fin = derecha
            q = j
        stats["anclados"] += len(ancla)
        stats["interpolados"] += len(unidades) - len(ancla)
        for x, u in enumerate(unidades):
            salida.append({"t0": r3(tiempos[x][0] + off), "t1": r3(tiempos[x][1] + off), "texto": u})
    return salida, stats


def ocultos_motion(base):
    """Intervalos [inicio, fin) de la base donde hay texto en motion: ahí no van subtítulos."""
    return [[el["inicio"], el["fin"]] for el in base
            if el.get("tipo") == "motion" and el.get("plantilla") in MOTION_TEXTO]


# --- Clips y encuadre -----------------------------------------------------------------------------------------------

def ventana(seg, src):
    a, b = float(seg["inicio"]), float(seg["fin"])
    mm = seg.get("mejor_momento")
    centro = float(mm) if isinstance(mm, (int, float)) else (a + b) / 2
    ini = max(a, min(centro - src / 2, b - src))
    return ini, ini + src


def repartir(L, segs):
    """Reparte L segundos entre los clips elegidos. Si un clip es corto, encadena el siguiente; la velocidad nunca baja de 0,85."""
    out, resto, idx, guard = [], float(L), 0, 0
    n = len(segs)
    while resto > 0.005:
        guard += 1
        if guard > 60:
            raise SystemExit("No consigo cubrir el bloque con los clips elegidos.")
        s = segs[idx % n]
        dur_s = float(s["fin"]) - float(s["inicio"])
        quedan = n - idx if idx < n else 1
        obj = resto / quedan
        if dur_s + 1e-9 >= obj:
            pieza, vel, src = obj, 1.0, obj
        elif dur_s >= VELOCIDAD_MIN * obj:
            pieza, vel, src = obj, dur_s / obj, dur_s
        else:
            pieza, vel, src = dur_s, 1.0, dur_s
        ini, fin = ventana(s, src)
        out.append((s, ini, fin, vel, pieza))
        resto -= pieza
        idx += 1
    return out


def decidir_encuadre(ancho, alto, formato, foco=None):
    W, H = FORMATOS[formato]
    if not ancho or not alto:
        return {"modo": "centro", "x": 0.5, "y": 0.5, "zoom": 1.0}, "sin medidas del clip: centrado"
    ac, af = ancho / alto, W / H
    perdido = 1 - min(ac / af, af / ac)
    if perdido > MAX_RECORTE_PERDIDO:
        return {"modo": "relleno-desenfocado"}, f"el recorte perdería {perdido:.0%}: relleno desenfocado"
    if foco:
        return {"modo": "foco", "x": foco[0], "y": foco[1], "zoom": 1.0}, f"foco del catálogo (pierde {perdido:.0%})"
    return {"modo": "centro", "x": 0.5, "y": 0.5, "zoom": 1.0}, f"centrado (pierde {perdido:.0%})"


def foco_de(*fuentes):
    for f in fuentes:
        if isinstance(f, dict) and isinstance(f.get("foco"), dict) and "x" in f["foco"] and "y" in f["foco"]:
            return (float(f["foco"]["x"]), float(f["foco"]["y"]))
    return None


# --- Textos y plantillas motion --------------------------------------------------------------------------------------

def clave_web(v):
    """Web normalizada: sin http(s)://, sin www. y sin barra final, en minúsculas."""
    s = str(v or "").strip().lower()
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    return s.rstrip("/")


def mismo_contacto(a, b):
    """Dos textos son el mismo dato de contacto si sus dígitos coinciden (o sus últimos 7 dígitos, sin prefijo),
    o si son la misma web (clave_web)."""
    da, db = re.sub(r"\D", "", a or ""), re.sub(r"\D", "", b or "")
    if len(da) >= 7 and len(db) >= 7:
        return da[-7:] == db[-7:]
    wa, wb = clave_web(a), clave_web(b)
    return bool(wa) and wa == wb


# --- Entrada de los ítems con la voz (lista-check y titulos-escalonados) ----------------------------------------------

PALABRAS_VACIAS = {"a", "al", "con", "como", "cuando", "de", "del", "el", "ella", "ellos", "en", "es", "esa", "ese", "eso",
                   "esta", "la", "las", "le", "lo", "los", "mas", "me", "no", "nos", "o", "para", "pero", "por", "que", "se",
                   "si", "son", "su", "sus", "te", "tu", "un", "una", "y", "ya"}


def clave_palabra(texto):
    """Palabra en minúsculas, sin tildes ni signos."""
    return re.sub(r"[\W_]", "", k.normalizar(texto))


def clave_significativa(texto):
    """Primera palabra del texto que no es vacía (si todas lo son, la primera)."""
    claves = [c for c in (clave_palabra(w) for w in str(texto or "").split()) if c]
    sig = [c for c in claves if c not in PALABRAS_VACIAS]
    return (sig or claves or [""])[0]


def casa_palabra(a, b):
    """Coincide si son iguales, si una es prefijo de la otra (4 letras o más) o si comparten la raíz (5 letras)."""
    if not a or not b:
        return False
    if a == b:
        return True
    m = min(len(a), len(b))
    if m >= 4 and (a.startswith(b) or b.startswith(a)):
        return True
    return m >= 5 and a[:5] == b[:5]


def tiempos_de_entrada(marcas, D, frac):
    """Tiempos (s desde el inicio del elemento, duración D) para cada elemento. marcas[i]: tiempo de la palabra que casa
    con el elemento i, o None. Los que no casan se reparten de forma uniforme entre sus vecinos; si ninguno casa, se
    reparten uniformes en el primer «frac» del elemento."""
    n = len(marcas)
    if n == 0:
        return []
    if all(m is None for m in marcas):
        return [round((i + 0.5) * frac * D / n, 3) for i in range(n)]
    conocidos = [(i, m) for i, m in enumerate(marcas) if m is not None]
    fijos = [(-1, 0.0)] + conocidos + [(n, max(frac * D, conocidos[-1][1] + 0.3))]
    out = list(marcas)
    for (ia, ta), (ib, tb) in zip(fijos, fijos[1:]):
        for i in range(ia + 1, ib):
            out[i] = ta + (i - ia) * (tb - ta) / (ib - ia)
    prev = 0.0
    for i in range(n):
        out[i] = max(round(out[i], 3), prev)
        prev = out[i]
    return out


def sincronizar_entrada(plantilla, datos, tb, palabras_voz):
    """Añade datos['tiempos'] a lista-check (un tiempo por ítem) y titulos-escalonados (uno por línea): cada ítem entra
    cuando se dice su primera palabra significativa en la locución del bloque. Devuelve [(texto, marca o None)] para
    informar, o None si la plantilla no se sincroniza."""
    if plantilla == "lista-check":
        textos, frac = list(datos.get("items") or []), 0.8
    elif plantilla == "titulos-escalonados":
        textos, frac = list(datos.get("lineas") or []), 0.6
    else:
        return None
    ini, fin = float(tb["inicio"]), float(tb["fin"])
    voz = [(clave_palabra(w["texto"]), float(w["t0"]) - ini) for w in palabras_voz
           if ini - 0.01 <= float(w["t0"]) < fin]
    marcas, pos, informe = [], 0, []
    for txt in textos:
        c = clave_significativa(txt)
        hit = next((j for j in range(pos, len(voz)) if casa_palabra(c, voz[j][0])), None)
        if hit is None:
            marcas.append(None)
        else:
            marcas.append(max(0.0, voz[hit][1] - 0.1))   # el ítem entra un poco antes de su palabra
            pos = hit + 1
        informe.append((txt, marcas[-1]))
    if textos:
        datos["tiempos"] = tiempos_de_entrada(marcas, float(tb["L"]), frac)
    return informe


def datos_cta(textos, cta, contactos):
    """Pantalla final: el texto de pantalla es el título; el subtítulo y el botón solo si no repiten un dato de contacto
    ni el título. El teléfono sale solo en la plantilla (de la marca), nunca como subtítulo."""
    titulo = textos[0] if textos else "Contáctanos"
    otros = [t for t in textos[1:] if not any(mismo_contacto(t, c) for c in contactos)]
    boton = (cta.get("texto") or "").strip()
    sub = otros[0] if otros else ""
    if sub and k.normalizar(sub) in (k.normalizar(titulo), k.normalizar(boton)):
        sub = ""
    if boton and k.normalizar(boton) == k.normalizar(titulo):
        boton = ""
    return "cta-final", {"titulo": titulo, "subtitulo": sub, "boton": boton}


def datos_motion(b, rol, g, brief, aviso_bloque, contactos=()):
    textos = [str(t).strip() for t in (b.get("texto_pantalla") or []) if str(t).strip()]
    cta = g.get("cta") or {}
    if rol == "cta":
        return datos_cta(textos, cta, contactos)
    # El guion puede elegir la plantilla del bloque («plantilla» y, opcional, «datos»); si faltan datos se sacan de texto_pantalla.
    elegida = (b.get("plantilla") or "").strip()
    if elegida in ("lista-check", "palabra-clave", "titulos-escalonados", "cifra-oferta"):
        d = dict(b.get("datos") or {})
        if elegida == "lista-check":
            d.setdefault("titulo", textos[0] if textos else "")
            d.setdefault("items", textos[1:5])
            if not 2 <= len(d["items"]) <= 4:
                aviso_bloque(f"{b['id']}: lista-check pide 2–4 ítems y tiene {len(d['items'])}.")
        elif elegida == "palabra-clave":
            d.setdefault("antes", textos[0] if len(textos) > 1 else "")
            d.setdefault("palabra", textos[1] if len(textos) > 1 else (textos[0] if textos else ""))
            d.setdefault("despues", " ".join(textos[2:]))
        elif elegida == "titulos-escalonados":
            d.setdefault("lineas", textos[:4])
            d.setdefault("destacar", [i for i, t in enumerate(textos[:4]) if "?" in t or "!" in t] or [len(textos[:4]) - 1])
            d.setdefault("fondo", "primario" if rol == "gancho" else "fondo")
        elif elegida == "cifra-oferta":
            d.setdefault("valor", textos[0] if textos else "")
            d.setdefault("etiqueta", " ".join(textos[1:]))
            d.setdefault("nota", brief.get("oferta") or "")
        return elegida, d
    if rol == "oferta":
        valor = next((t for t in textos if re.search(r"\d", t)), textos[0] if textos else "")
        etiqueta = " ".join(t for t in textos if t != valor)
        return "cifra-oferta", {"valor": valor, "etiqueta": etiqueta, "nota": brief.get("oferta") or ""}
    lineas = textos
    if not lineas:
        loc = (b.get("locucion") or "").strip()
        lineas = [x.strip() for x in re.split(r"(?<=[.!?])\s+|,\s+", loc) if x.strip()][:4]
        aviso_bloque(f"{b['id']}: sin texto_pantalla; las líneas salen de la locución.")
    if len(lineas) < 2:
        aviso_bloque(f"{b['id']}: solo {len(lineas)} línea(s) de texto; la plantilla pide 2–4.")
    destacar = [i for i, t in enumerate(lineas) if "?" in t or "!" in t] or ([len(lineas) - 1] if len(lineas) > 1 else [])
    return "titulos-escalonados", {"lineas": lineas[:4], "destacar": destacar[:4],
                                   "fondo": "primario" if rol == "gancho" else "fondo"}


def cartelas_de(tb, textos, con_subtitulos=False):
    """Cartelas sobre clips o imágenes: una por bloque (titulo + subtitulo) o una por texto si hay más de dos.
    Con subtítulos activos, la cartela sube (datos.y 0,45 de la zona segura) para no taparlos (abajo)."""
    if not textos:
        return []
    ini = tb["inicio"] + (0.3 if tb["L"] >= 1.5 else 0.0)
    fin = tb["fin"] - 0.2
    y = 0.45 if con_subtitulos else 0.58
    if len(textos) <= 2:
        return [{"tipo": "cartela", "plantilla": "cartela-inferior", "bloque": tb["id"], "inicio": r3(round(ini * FPS) / FPS),
                 "fin": r3(round(fin * FPS) / FPS),
                 "datos": {"titulo": textos[0], "subtitulo": textos[1] if len(textos) > 1 else "", "y": y}}]
    paso = (fin - ini) / len(textos)
    return [{"tipo": "cartela", "plantilla": "cartela-inferior", "bloque": tb["id"], "inicio": r3(round((ini + j * paso) * FPS) / FPS),
             "fin": r3(round((ini + (j + 1) * paso) * FPS) / FPS), "datos": {"titulo": t, "subtitulo": "", "y": y}}
            for j, t in enumerate(textos)]


def genero_para_tono(tono):
    t = k.normalizar(tono or "")
    if re.search(r"calid|cercan|famili|amabl|humano", t):
        return "lofi", "tono cálido o cercano"
    if re.search(r"energ|tecnolog|dinam|intens|moderno|futur", t):
        return "synthwave", "tono enérgico o tecnológico"
    return "lofi", "tono sin definir: lofi por defecto (confírmalo con el usuario)"


def generar_musica(genero, dur, salida):
    node = k.node_kit()
    if not node:
        raise RuntimeError("no encuentro node (ni en el PATH ni en kit.json del kit)")
    if not os.path.isfile(MUSICA_CJS):
        raise RuntimeError(f"no existe {MUSICA_CJS}")
    os.makedirs(os.path.dirname(salida), exist_ok=True)
    r = subprocess.run([node, MUSICA_CJS, "music", genero, str(int(math.ceil(dur))), salida],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    if not os.path.isfile(salida):
        raise RuntimeError(f"musica.cjs no generó el archivo: {(r.stderr or r.stdout)[-300:]}")


def marca_pieza(mi, r, g):
    pal = dict(mi.get("paleta") or {})
    for clave, defecto in (("primario", "#1d4ed8"), ("secundario", "#0f172a"), ("acento", "#f59e0b"),
                           ("fondo", "#ffffff"), ("texto", "#111111")):
        pal.setdefault(clave, defecto)
    tip = mi.get("tipografias") or {}

    arch = tip.get("archivos") or {}

    def familia(clave, defecto):
        a_f = arch.get(clave) or {}
        if a_f.get("archivo") and os.path.isfile(a_f["archivo"]):
            return {"familia": a_f.get("familia") or defecto, "archivo": a_f["archivo"],
                    "peso": a_f.get("peso") or (800 if clave == "titulos" else 400)}
        if not isinstance(tip.get(clave), str):
            return {"familia": defecto, "archivo": None, "peso": 800 if clave == "titulos" else 400}
        libre = (tip.get("libre") or {}).get(clave, True)
        nombre = tip[clave] if libre else ((tip.get("equivalente_libre") or {}).get(clave) or tip[clave])
        return {"familia": nombre, "archivo": None, "peso": 800 if clave == "titulos" else 400}

    logo = (mi.get("logo") or {}).get("archivo")
    logo_abs = os.path.join(r.cliente, logo) if logo else None
    if logo_abs and not os.path.isfile(logo_abs):
        aviso(f"el logo {logo} no existe; la pieza sale sin logo.")
        logo_abs = None
    c = dict(mi.get("contacto") or {})
    cta = g.get("cta") or {}
    for campo in ("telefono", "whatsapp", "web", "direccion"):
        if not c.get(campo) and cta.get(campo):
            c[campo] = cta[campo]
    redes = c.get("redes") or []
    if isinstance(redes, list):
        redes = {re.sub(r"^https?://(www\.)?", "", u).split("/")[0]: u for u in redes if isinstance(u, str)}
    contacto = {"telefono": c.get("telefono") or None, "whatsapp": c.get("whatsapp") or None,
                "web": c.get("web") or None, "email": c.get("email") or None,
                "direccion": c.get("direccion") or None, "redes": redes}
    return {"nombre": mi.get("nombre") or r.nombre_cliente, "paleta": pal,
            "tipografias": {"titulos": familia("titulos", "Sans"), "cuerpo": familia("cuerpo", "Sans")},
            "logo": logo_abs, "contacto": contacto}


# --- Planear ---------------------------------------------------------------------------------------------------------

def cmd_planear(a, r):
    g = k.leer_json(os.path.join(r.campana_dir, "guion.json"))
    if g is None:
        raise SystemExit("No existe guion.json. Haz antes el guion (guion.py).")
    brief = k.leer_json(r.brief) or {}
    mi = k.leer_json(os.path.join(r.marca, "marca-inferida.json"))
    if mi is None:
        raise SystemExit("Falta marca/marca-inferida.json (marca.py proponer).")
    cat = k.leer_json(r.catalogo_json)
    if cat is None:
        raise SystemExit("Falta banco/catalogo.json.")
    formatos = [x.strip() for x in a.formatos.split(",") if x.strip()] if a.formatos else (g.get("formatos") or ["9:16"])
    for f in formatos:
        if f not in FORMATOS:
            raise SystemExit(f"Formato no válido: «{f}». Usa: {', '.join(FORMATOS)}")
    if motion_disponible() and not ((mi.get("tipografias") or {}).get("archivos")):
        print("Descargando tipografías libres de la marca (motion.py fuentes)…")
        subprocess.run([sys.executable, MOTION, "fuentes", "--cliente", r.cliente], check=False)
        mi = k.leer_json(os.path.join(r.marca, "marca-inferida.json")) or mi
    bloques, total = tiempos_bloques(g, respetar_objetivo=(getattr(a, "duracion", "objetivo") == "objetivo"))
    objetivo = float(g.get("duracion_objetivo") or 0)
    if objetivo and abs(total - objetivo) > 0.10 * objetivo:
        aviso(f"la pieza dura {total:.1f} s y el objetivo es {objetivo:g} s (más de ±10 %).")
    cta_b = next((x for x in bloques if x["rol"] == "cta"), None)

    # voz y subtítulos
    toma = toma_de_voz(r, g)
    voz_segs = []
    if toma:
        for bt in bloques:
            if bt["voz"]:
                voz_segs.append({"bloque": bt["id"], "pieza_inicio": r3(bt["inicio"]), "pieza_fin": r3(bt["inicio"] + bt["L"]),
                                 "archivo_inicio": r3(bt["voz"][0]), "archivo_fin": r3(bt["voz"][1])})
    subs_on = a.subtitulos == "si"
    # palabras alineadas con la voz: sirven a los subtítulos y a sincronizar la entrada de los ítems motion
    palabras_voz = []
    if toma:
        palabras_voz, est_sub = alinear_subtitulos(g["bloques"], palabras_de_toma(toma), voz_segs)
        if subs_on:
            print(f"Subtítulos: {est_sub['anclados']} unidades ancladas a la voz y {est_sub['interpolados']} interpoladas "
                  f"(texto escrito de la locución; {len(palabras_voz)} en total).")
    palabras = palabras_voz if subs_on else []

    # música
    musica_path = None
    if a.musica == "ninguna":
        pass
    elif a.musica == "auto":
        genero, motivo = genero_para_tono(mi.get("tono"))
        if "por defecto" in motivo:
            aviso(f"{motivo}.")
        destino = os.path.join(r.campana_dir, "montaje", "musica.wav")
        meta = k.leer_json(os.path.join(r.campana_dir, "montaje", "musica.json")) or {}
        if os.path.isfile(destino) and meta.get("genero") == genero and float(meta.get("duracion", 0)) >= total - 0.01:
            musica_path = destino
            print(f"Música reutilizada: {destino} ({meta['genero']}, {meta['duracion']} s)")
        else:
            try:
                generar_musica(genero, total, destino)
                k.guardar_json(os.path.join(r.campana_dir, "montaje", "musica.json"), {"genero": genero, "duracion": total})
                musica_path = destino
                print(f"Música generada: {genero} ({motivo}), {total:.1f} s → {destino}")
            except RuntimeError as e:
                aviso(f"no pude generar la música ({e}). La pieza sale sin música.")
    else:
        if not os.path.isfile(a.musica):
            raise SystemExit(f"No existe el archivo de música {a.musica}.")
        musica_path = os.path.abspath(a.musica)

    # catálogo
    seg_por_id = {s["id"]: s for s in cat.get("segmentos", [])}
    video_por_id = {v["id"]: v for v in cat.get("videos", [])}
    marca = marca_pieza(mi, r, g)
    cta_guion = g.get("cta") or {}
    contactos = [marca["contacto"].get(c) for c in ("telefono", "whatsapp", "web") if marca["contacto"].get(c)]

    base_formatos = {}
    for f in formatos:
        W, H = FORMATOS[f]
        base, superior = [], []
        ctx = {"f": f, "W": W, "H": H, "seg": seg_por_id, "vid": video_por_id, "r": r, "g": g, "brief": brief,
               "mi": mi, "a": a, "total_bloques": len(bloques)}
        for tb in bloques:
            b = tb["b"]
            rol, bid = tb["rol"], tb["id"]
            elems = []
            tipo_entrada = "corte" if (tb["i"] == 0 or rol == "cta") else a.transicion
            if b.get("visual") == "clip":
                elems = elementos_clip(tb, ctx, tipo_entrada)
                superior += cartelas_de(tb, [str(t) for t in (b.get("texto_pantalla") or [])], subs_on and bool(palabras))
            elif b.get("visual") == "imagen":
                img = resolver_imagen(b, r)
                if img:
                    enc = ({"modo": "relleno-desenfocado"} if img_ratio_pierde(img, f)
                           else {"modo": "centro", "x": 0.5, "y": 0.5, "zoom": 1.0})
                    elems = [{"tipo": "imagen", "archivo": img, "bloque": bid, "inicio": r3(tb["inicio"]), "fin": r3(tb["fin"]),
                              "encuadre": enc, "movimiento": "acercar",
                              "transicion_entrada": transicion_obj(tipo_entrada)}]
                    superior += cartelas_de(tb, [str(t) for t in (b.get("texto_pantalla") or [])], subs_on and bool(palabras))
                else:
                    aviso(f"{bid}: visual «imagen» sin archivo (campo «imagen» del guion o imagen en la campaña); uso motion.")
            if not elems:
                plantilla, datos = datos_motion(b, rol, g, brief, aviso, contactos)
                informe = sincronizar_entrada(plantilla, datos, tb, palabras_voz)
                if informe is not None and f == formatos[0]:
                    ok = [x for x in informe if x[1] is not None]
                    print(f"  {bid} ({plantilla}): {len(ok)}/{len(informe)} casan con la voz: " +
                          "; ".join(f"«{t}» {'→ ' + format(m, '.2f') + ' s' if m is not None else 'repartido'}" for t, m in informe))
                elems = [{"tipo": "motion", "plantilla": plantilla, "bloque": bid, "inicio": r3(tb["inicio"]),
                          "fin": r3(tb["fin"]), "datos": datos, "transicion_entrada": transicion_obj(tipo_entrada)}]
            base += elems

        # logo: de inicio a fin, salvo durante el cta
        if marca["logo"]:
            fin_logo = cta_b["inicio"] if cta_b else total
            if fin_logo > 0:
                superior.append({"tipo": "logo", "inicio": 0.0, "fin": r3(fin_logo),
                                 "datos": {"posicion": "arriba-derecha", "opacidad": 0.9}})

        # barrido: franja de la capa superior centrada en el corte al cta (no añade tiempo a la pieza)
        cta_idx = next((x for x in bloques if x["rol"] == "cta"), None)
        if cta_idx and cta_idx["i"] > 0:
            corte = float(cta_idx["inicio"])
            superior.append({"tipo": "barrido", "inicio": r3(corte - BARRIDO_MEDIO), "fin": r3(corte + BARRIDO_MEDIO),
                             "datos": {"pivote": r3(corte)}})

        # subtítulos: fuera de los bloques de motion con texto (salvo --subtitulos-en-motion)
        ocultos = [] if a.subtitulos_en_motion else ocultos_motion(base)
        palabras_f = [w for w in palabras if not any(x0 <= w["t0"] < x1 for x0, x1 in ocultos)]
        if ocultos and len(palabras_f) < len(palabras):
            print(f"  {f}: {len(palabras) - len(palabras_f)} unidades de subtítulo quitadas en bloques de motion con texto.")

        # contiguidad
        controlar_contigua(base, total)
        voz_obj = None
        if toma:
            voz_obj = {"archivo": toma["wav"], "inicio": 0.0, "toma": toma["nombre"], "segmentos": voz_segs}
        pieza = {
            "version": 1, "formato": f, "ancho": W, "alto": H, "fps": FPS, "duracion": r3(total),
            "zona_segura": dict(ZONA), "campaña": r.campana, "cliente": r.nombre_cliente,
            "marca": marca,
            "voz": voz_obj,
            "musica": ({"archivo": musica_path, "bajo_voz_db": BAJO_VOZ_DB, "duck_db": DUCK_DB} if musica_path else None),
            "bloques": [{"id": bt["id"], "rol": bt["rol"], "inicio": r3(bt["inicio"]), "fin": r3(bt["fin"])} for bt in bloques],
            "base": base,
            "superior": superior,
            "subtitulos": {"activo": subs_on and bool(palabras_f), "estilo": "palabra-activa", "max_palabras": 4,
                           "palabras": palabras_f, "ocultos": ocultos},
            "salida": {"carpeta": os.path.join(r.campana_dir, "montaje", slug(f)),
                       "final": os.path.join(r.campana_dir, "final", f"{r.campana}-{slug(f)}.mp4")},
        }
        p = ruta_pieza(r, f)
        k.guardar_json(p, pieza)
        base_formatos[f] = p
        imprimir_resumen(f, pieza)
        print(f"→ {p}")
    print(f"Planear terminado: {len(formatos)} formato(s), duración {total:.2f} s.")
    return 0


def transicion_obj(tipo):
    return {"tipo": tipo, "duracion": TRANSICIONES.get(tipo, 0.0)}


def resolver_imagen(b, r):
    ruta = b.get("imagen")
    if ruta:
        cand = ruta if os.path.isabs(ruta) else os.path.join(r.campana_dir, ruta)
        if os.path.isfile(cand):
            return cand
        aviso(f"{b['id']}: la imagen «{ruta}» no existe.")
    ent = r.entrada
    if os.path.isdir(ent):
        for n in sorted(os.listdir(ent)):
            if os.path.splitext(n)[1].lower() in k.EXT_IMAGEN:
                return os.path.join(ent, n)
    return None


def img_ratio_pierde(img, f):
    """Imágenes: relleno desenfocado si el recorte perdería demasiado (se mide con el tamaño real)."""
    try:
        info = k.info_medio(img)
        ac, af = (info["ancho"] or 1) / (info["alto"] or 1), FORMATOS[f][0] / FORMATOS[f][1]
        return 1 - min(ac / af, af / ac) > MAX_RECORTE_PERDIDO
    except (RuntimeError, ValueError, TypeError):
        return False


def elementos_clip(tb, ctx, tipo_entrada):
    b, bid = tb["b"], tb["id"]
    ids = list(b.get("clips") or [])
    if not ids:
        sug = b.get("clips_sugeridos") or []
        if not sug:
            raise SystemExit(f"{bid} ({tb['rol']}) es de clips y no tiene ninguno. Elige con guion.py sugerir-clips.")
        ids = [sug[0]["id"]]
        aviso(f"{bid}: sin clips elegidos; uso el primero de clips_sugeridos ({ids[0]}).")
    segs = []
    for cid in ids:
        s = ctx["seg"].get(cid)
        if s is None:
            raise SystemExit(f"{bid}: el clip {cid} no está en el banco.")
        if s.get("usable") is False:
            raise SystemExit(f"{bid}: el clip {cid} está marcado como no usable.")
        vid = s.get("video_id") or cid.rsplit("-", 1)[0]
        v = ctx["vid"].get(vid)
        if v is None:
            raise SystemExit(f"{bid}: no encuentro el video {vid} del clip {cid} en el banco.")
        orig = os.path.join(ctx["r"].cliente, v["ruta"])
        if not os.path.isfile(orig):
            raise SystemExit(f"{bid}: no existe el original {orig}.")
        segs.append((s, v, orig))
    if len(set(ids)) < len(ids):
        aviso(f"{bid}: hay clips repetidos en el bloque.")
    piezas = repartir(tb["L"], [x[0] for x in segs])
    if len(piezas) > len(segs):
        aviso(f"{bid}: los clips no bastan para el bloque; se repite alguno (revisa el guion).")
    por_id = {x[0]["id"]: x for x in segs}
    N = round((tb["fin"] - tb["inicio"]) * FPS)  # fotogramas del bloque
    elems, prev_f, acum = [], 0, 0.0
    for n, (s, ini, fin, vel, pieza) in enumerate(piezas):
        seg, v, orig = por_id[s["id"]]
        acum += pieza
        f_fin = N if n == len(piezas) - 1 else round(acum * FPS)
        f_fin = min(max(f_fin, prev_f + 1), N - (len(piezas) - 1 - n))
        dur_f = (f_fin - prev_f) / FPS
        t_ini = tb["inicio"] + prev_f / FPS
        vel_real = (fin - ini) / dur_f
        enc, motivo = decidir_encuadre(v.get("ancho"), v.get("alto"), ctx["f"], foco_de(s, v))
        if vel_real < 0.999:
            motivo += f"; velocidad {vel_real:.2f}"
        elems.append({"tipo": "clip", "id": s["id"], "bloque": bid, "archivo": orig,
                      "entrada": r3(ini), "salida": r3(fin), "inicio": r3(t_ini), "fin": r3(t_ini + dur_f),
                      "velocidad": r3(vel_real), "encuadre": enc, "movimiento": "ninguno",
                      "encuadre_motivo": motivo,
                      "transicion_entrada": transicion_obj(tipo_entrada if n == 0 else "corte")})
        prev_f = f_fin
    elems[-1]["fin"] = r3(tb["fin"])
    return elems


def controlar_contigua(base, total):
    previo = 0.0
    for i, el in enumerate(base):
        if abs(el["inicio"] - previo) > 0.002:
            raise SystemExit(f"La base no es contigua en el elemento {i} ({el['inicio']} ≠ {previo}).")
        if el["fin"] <= el["inicio"]:
            raise SystemExit(f"El elemento {i} tiene duración no positiva.")
        previo = el["fin"]
    if abs(previo - total) > 0.002:
        raise SystemExit(f"La base termina en {previo} y la pieza dura {total}.")
    for el in base:
        if el["tipo"] == "clip":
            if not os.path.isfile(el["archivo"]):
                raise SystemExit(f"No existe el archivo {el['archivo']}.")


def imprimir_resumen(f, pieza):
    print(f"\nPieza {f} · {pieza['duracion']:.2f} s · {pieza['ancho']}x{pieza['alto']}")
    for bl in pieza["bloques"]:
        elems = [e for e in pieza["base"] if e["bloque"] == bl["id"]]
        desc = []
        for e in elems:
            if e["tipo"] == "clip":
                desc.append(f"{e['id']} [{e['encuadre']['modo']}{' v' + str(e['velocidad']) if e['velocidad'] < 0.999 else ''}]")
            else:
                desc.append(e["tipo"] + (f":{e['plantilla']}" if e["tipo"] == "motion" else ""))
        print(f"  {bl['id']} {bl['rol']:<13} {bl['inicio']:6.2f}–{bl['fin']:6.2f} s  {'; '.join(desc)}")
        for e in elems:
            if e["tipo"] == "clip":
                print(f"       {e['id']}: {e['encuadre_motivo']}")
    print(f"  subtítulos: {len(pieza['subtitulos']['palabras'])} palabras · música: "
          f"{'sí' if pieza['musica'] else 'no'} · voz: {'sí' if pieza['voz'] else 'no'}")


# --- Render ----------------------------------------------------------------------------------------------------------

def lufs_integrado(ruta):
    r = k.ejecutar(["ffmpeg", "-hide_banner", "-nostats", "-i", ruta, "-af", "ebur128", "-f", "null", "-"])
    m = re.findall(r"I:\s+(-?[\d.]+)\s+LUFS", r.stderr)
    if not m:
        raise RuntimeError(f"no pude medir la sonoridad de {ruta}")
    return float(m[-1])


def medir_loudnorm(ruta):
    r = k.ejecutar(["ffmpeg", "-hide_banner", "-nostats", "-i", ruta, "-af", "loudnorm=I=-14:TP=-1:LRA=11:print_format=json",
                    "-f", "null", "-"])
    m = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)
    if not m:
        raise RuntimeError("loudnorm no devolvió las medidas de la primera pasada")
    return json.loads(m[-1])


def filtro_encuadre(enc, W, H):
    modo = enc.get("modo", "centro")
    if modo == "relleno-desenfocado":
        rad = max(4, min(W, H) // 25)
        return (f"split=2[bgs][fgs];[bgs]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"boxblur=luma_radius={rad}:luma_power=3,eq=brightness=-0.18[bg];"
                f"[fgs]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    fx = min(max(float(enc.get("x", 0.5)), 0.0), 1.0)
    fy = min(max(float(enc.get("y", 0.5)), 0.0), 1.0)
    z = float(enc.get("zoom", 1.0)) or 1.0
    sw, sh = int(round(W * z)), int(round(H * z))
    return (f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:(in_w-{W})*{fx:.4f}:(in_h-{H})*{fy:.4f}")


def filtro_movimiento(mov, W, H, dur):
    if mov not in ("acercar", "alejar"):
        return ""
    n = max(1, round(dur * FPS))
    expr = f"1+0.08*on/{n}" if mov == "acercar" else f"1.08-0.08*on/{n}"
    return (f"scale={2 * W}:{2 * H},zoompan=z='{expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s={W}x{H}:fps={FPS}")


def codif_parte(borrador):
    return ["-c:v", "libx264", "-preset", PRESET_BORRADOR if borrador else PRESET_PARTE,
            "-crf", str(CRF_BORRADOR if borrador else CRF_PARTE), "-pix_fmt", "yuv420p", "-r", str(FPS), "-an"]


def parte_clip(el, ext, W, H, dur_orig, salida, borrador):
    dur_total = (el["fin"] - el["inicio"]) + ext
    v = float(el.get("velocidad") or 1.0)
    src_ini = float(el["entrada"])
    src_len = dur_total * v
    vf = [f"setpts=(PTS-STARTPTS)/{v:.6f}" if abs(v - 1) > 1e-6 else "setpts=PTS-STARTPTS", f"fps={FPS}"]
    if src_ini + src_len > dur_orig + 0.01:
        vf.append("tpad=stop_mode=clone:stop_duration=15")
    chain = ",".join(vf)
    chain += "," + filtro_encuadre(el.get("encuadre") or {}, W, H)
    mov = filtro_movimiento(el.get("movimiento"), W, H, dur_total)
    if mov:
        chain += "," + mov
    chain += ",setsar=1,format=yuv420p"
    args = ["-ss", f"{src_ini:.3f}", "-t", f"{src_len:.3f}", "-i", el["archivo"], "-vf", chain,
            *codif_parte(borrador), "-t", f"{dur_total:.3f}", "-movflags", "+faststart", salida]
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args])


def parte_imagen(el, ext, W, H, salida, borrador):
    dur_total = (el["fin"] - el["inicio"]) + ext
    chain = f"fps={FPS}," + filtro_encuadre(el.get("encuadre") or {}, W, H)
    mov = filtro_movimiento(el.get("movimiento"), W, H, dur_total)
    if mov:
        chain += "," + mov
    chain += ",setsar=1,format=yuv420p"
    args = ["-loop", "1", "-framerate", str(FPS), "-i", el["archivo"], "-vf", chain, *codif_parte(borrador),
            "-t", f"{dur_total:.3f}", "-movflags", "+faststart", salida]
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args])


def fuente_respaldo():
    if os.path.isfile(FUENTE_RESPALDO):
        return FUENTE_RESPALDO
    try:
        f = subprocess.run(["fc-match", "-f", "%{file}", "sans"], capture_output=True, text=True).stdout.strip()
        if f and os.path.isfile(f):
            return f
    except OSError:
        pass
    raise SystemExit("No encuentro una fuente para el sustituto de motion (instala fontconfig o pon fuentes en la marca).")


def textos_de_datos(datos):
    out = []
    for v in datos.values():
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
        elif isinstance(v, list):
            out += [str(x).strip() for x in v if isinstance(x, str) and str(x).strip()]
    return out


def sustituto_base(el, pieza, W, H, dur_total, salida, tmp):
    pal = pieza["marca"]["paleta"]
    bg = pal["primario"]
    rgb = [int(bg[i:i + 2], 16) for i in (1, 3, 5)] if re.fullmatch(r"#[0-9a-fA-F]{6}", bg or "") else [30, 30, 30]
    lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    color_texto = "#222222" if lum > 150 else "#ffffff"
    tf = os.path.join(tmp, os.path.basename(salida) + ".txt")
    with open(tf, "w", encoding="utf-8") as f:
        f.write("\n".join(textos_de_datos(el.get("datos") or {})) or " ")
    fuente = fuente_respaldo()
    vf = (f"drawtext=fontfile={fesc(fuente)}:textfile={fesc(tf)}:fontcolor={color_texto}:"
          f"fontsize={max(24, H // 18)}:x=(w-text_w)/2:y=(h-text_h)/2:line_spacing={max(6, H // 60)}")
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                "-i", f"color=c={bg}:s={W}x{H}:r={FPS}:d={dur_total:.3f}", "-vf", vf,
                *codif_parte(False), "-movflags", "+faststart", tmp])


def normalizar_parte(origen, W, H, dur_total, salida):
    vf = f"scale={W}:{H}:flags=lanczos,setsar=1,format=yuv420p,fps={FPS},tpad=stop_mode=clone:stop_duration=1"
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", origen, "-vf", vf, "-t", f"{dur_total:.3f}",
                *codif_parte(False), "-movflags", "+faststart", salida])


def parte_motion(i, el, P, pieza, W, H, dur_total, salida, tmp_motion):
    """Base motion: motion.py si existe (y se normaliza a la pieza); si no, el sustituto."""
    if motion_disponible():
        k.ejecutar([sys.executable, MOTION, "base", "--pieza", P, "--indice", str(i), "--salida", tmp_motion])
        normalizar_parte(tmp_motion, W, H, dur_total, salida)
    else:
        aviso_motion_una_vez()
        sustituto_base(el, pieza, W, H, dur_total, salida, os.path.dirname(salida))


def capa_superior(P, pieza, W, H, dur, salida, tmp):
    if motion_disponible():
        k.ejecutar([sys.executable, MOTION, "superior", "--pieza", P, "--salida", tmp])
        os.replace(tmp, salida)
    else:
        aviso_motion_una_vez()
        k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"color=c=black@0.0:s={pieza['ancho']}x{pieza['alto']}:r={FPS}:d={dur:.3f}",
                    "-vf", "format=yuva444p10le", "-c:v", "prores_ks", "-profile:v", "4444",
                    "-pix_fmt", "yuva444p10le", tmp])
        os.replace(tmp, salida)


def ganancia_musica(pieza):
    voz, mus = pieza.get("voz"), pieza.get("musica")
    if not (voz and mus):
        return 0.0
    lv = lufs_integrado(voz["archivo"])
    lm = lufs_integrado(mus["archivo"])
    return (lv - mus["bajo_voz_db"]) - lm


def mezcla_audio(pieza, salida, ganancia):
    """Voz por bloques (con su pausa y su relleno de silencio), música con ducking y mezcla en WAV a 48 kHz."""
    D = pieza["duracion"]
    voz, mus = pieza.get("voz"), pieza.get("musica")
    inputs, fc = [], []
    iv = im = None
    if voz:
        iv = len(inputs) // 2
        inputs += ["-i", voz["archivo"]]
    if mus:
        im = len(inputs) // 2
        inputs += ["-i", mus["archivo"]]
    etiqueta_voz = None
    if voz:
        segs = {s["bloque"]: s for s in voz["segmentos"]}
        nv = len(segs)
        fc.append(f"[{iv}:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit={nv}"
                  + "".join(f"[va{j}]" for j in range(nv)))
        j, trozos = 0, []
        for bi, bl in enumerate(pieza["bloques"]):
            L = bl["fin"] - bl["inicio"]
            if bl["id"] in segs:
                s = segs[bl["id"]]
                fc.append(f"[va{j}]atrim=start={s['archivo_inicio']:.3f}:end={s['archivo_fin']:.3f},asetpts=PTS-STARTPTS,"
                          f"apad=whole_dur={L:.3f},atrim=0:{L:.3f},asetpts=PTS-STARTPTS[vb{bi}]")
                j += 1
            else:
                fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{L:.3f},asetpts=PTS-STARTPTS[vb{bi}]")
            trozos.append(f"[vb{bi}]")
        fc.append("".join(trozos) + f"concat=n={len(trozos)}:v=0:a=1[voz]")
        etiqueta_voz = "[voz]"
    if mus:
        fc.append(f"[{im}:a]atrim=0:{D:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=stereo,"
                  f"volume={ganancia:.2f}dB,afade=t=in:st=0:d=1,afade=t=out:st={max(0.0, D - 2):.3f}:d=2[mus]")
    if etiqueta_voz and mus:
        fc.append("[voz]asplit=2[vsc][vmx]")
        fc.append("[mus][vsc]sidechaincompress=threshold=0.05:ratio=2:attack=20:release=400[mduck]")
        fc.append("[vmx][mduck]amix=inputs=2:duration=first:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[mez]")
    elif etiqueta_voz:
        fc.append("[voz]aformat=sample_rates=48000:channel_layouts=stereo[mez]")
    elif mus:
        fc.append("[mus]anull[mez]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{D:.3f}[mez]")
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
                "-map", "[mez]", "-t", f"{D:.3f}", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", salida])


def encode_final(partes, durs, trans, sup, mez, W, H, total, medidas, salida, borrador):
    inputs = []
    for p in partes:
        inputs += ["-i", p]
    inputs += ["-i", sup, "-i", mez]
    n = len(partes)
    # base de tiempo común: xfade y concat exigen la misma en todas las entradas
    fc = [f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[p{i}]" for i in range(n)]
    acc, S = "[p0]", durs[0]
    for kk in range(1, n):
        tipo, d = trans[kk]
        out = f"[x{kk}]"
        if d > 0:
            fc.append(f"{acc}[p{kk}]xfade=transition={XFADE[tipo]}:duration={d:.3f}:offset={S:.3f}{out}")
        else:
            fc.append(f"{acc}[p{kk}]concat=n=2:v=1:a=0{out}")
        acc = out
        S += durs[kk]
    fc.append(f"[{n}:v]scale={W}:{H},format=yuva444p[sup]")
    fc.append(f"{acc}[sup]overlay=format=auto,format=yuv420p,fps={FPS}[vout]")
    fc.append(f"[{n + 1}:a]aformat=sample_rates=48000:channel_layouts=stereo,loudnorm=I=-14:TP=-1:LRA=11:"
              f"measured_I={medidas['input_i']}:measured_TP={medidas['input_tp']}:measured_LRA={medidas['input_lra']}:"
              f"measured_thresh={medidas['input_thresh']}:offset={medidas['target_offset']}:linear=true[aout]")
    preset, crf = (PRESET_BORRADOR, CRF_BORRADOR) if borrador else (PRESET_FINAL, CRF_FINAL)
    cmd = ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-profile:v", "high", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", salida]
    k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, *cmd])


def render_formato(P, pieza, r, borrador):
    f = pieza["formato"]
    W, H = dims(f, borrador)
    carpeta = os.path.join(r.campana_dir, "montaje", slug(f))
    partes_dir = os.path.join(carpeta, "partes")
    os.makedirs(partes_dir, exist_ok=True)
    tiempos = {}
    base = pieza["base"]
    n = len(base)
    trans = []
    for el in base:
        t = el.get("transicion_entrada") or {"tipo": "corte", "duracion": 0}
        trans.append((t["tipo"], float(t.get("duracion", 0)) if t["tipo"] != "corte" else 0.0))
    ext = [trans[i + 1][1] if i + 1 < n else 0.0 for i in range(n)]
    durs = [r3(el["fin"] - el["inicio"]) for el in base]
    partes = []
    t0 = time.perf_counter()
    for i, el in enumerate(base):
        salida = os.path.join(partes_dir, f"{i:02d}-{el['tipo']}.mp4")
        partes.append(salida)
        dur_total = durs[i] + ext[i]
        defin = {"v": 2, "el": el, "ext": ext[i], "W": W, "H": H, "borrador": borrador, "tipo": el["tipo"]}
        if el["tipo"] == "clip":
            defin["stat"] = [os.path.getsize(el["archivo"]), int(os.path.getmtime(el["archivo"]))]
        if el["tipo"] == "imagen":
            defin["stat"] = [os.path.getsize(el["archivo"])]
        if el["tipo"] == "motion":
            defin.update({"marca": pieza["marca"], "motor": huella_motion(el["plantilla"])})
        h = hash_def(defin)
        marca_h = salida + ".hash"
        if os.path.isfile(salida) and leer_hash(marca_h) == h:
            print(f"  parte {i:02d} {el['tipo']}: al día (caché)")
            continue
        ts = time.perf_counter()
        tmp = salida + ".tmp.mp4"
        if el["tipo"] == "clip":
            parte_clip(el, ext[i], W, H, k.info_medio(el["archivo"])["duracion_s"] or 1e9, tmp, borrador)
        elif el["tipo"] == "imagen":
            parte_imagen(el, ext[i], W, H, tmp, borrador)
        else:
            parte_motion(i, el, P, pieza, W, H, dur_total, tmp, tmp + ".motion.mp4")
        os.replace(tmp, salida)
        with open(marca_h, "w", encoding="utf-8") as fh:
            fh.write(h)
        tiempos[f"parte {i:02d} {el['tipo']}"] = time.perf_counter() - ts
        print(f"  parte {i:02d} {el['tipo']}: {time.perf_counter() - ts:.1f} s")

    # capa superior (una vez por pieza)
    sup = os.path.join(partes_dir, "superior.mov")
    ts = time.perf_counter()
    h = hash_def({"superior": pieza["superior"], "logo": pieza["marca"]["logo"], "subs": pieza["subtitulos"],
                  "marca": pieza["marca"], "motor": huella_motion("superior"),
                  "dur": pieza["duracion"], "w": pieza["ancho"], "h": pieza["alto"]})
    if not (os.path.isfile(sup) and leer_hash(sup + ".hash") == h):
        capa_superior(P, pieza, pieza["ancho"], pieza["alto"], pieza["duracion"], sup, sup + ".tmp.mov")
        with open(sup + ".hash", "w", encoding="utf-8") as fh:
            fh.write(h)
    tiempos["superior"] = time.perf_counter() - ts
    print(f"  capa superior: {tiempos['superior']:.1f} s")

    # audio
    ts = time.perf_counter()
    g_mus = ganancia_musica(pieza)
    mez = os.path.join(partes_dir, "mezcla.wav")
    mezcla_audio(pieza, mez, g_mus)
    medidas = medir_loudnorm(mez)
    tiempos["audio"] = time.perf_counter() - ts
    print(f"  mezcla de audio: {tiempos['audio']:.1f} s (ganancia música {g_mus:+.1f} dB, "
          f"entrada {medidas['input_i']} LUFS, pico {medidas['input_tp']} dBTP)")

    # encadenado + superior + audio master + codificación (una sola codificación final)
    ts = time.perf_counter()
    total = pieza["duracion"]
    salida = os.path.join(carpeta, "borrador.mp4") if borrador else pieza["salida"]["final"]
    os.makedirs(os.path.dirname(salida), exist_ok=True)
    tmp = salida + ".tmp.mp4"
    encode_final(partes, durs, trans, sup, mez, W, H, total, medidas, tmp, borrador)
    os.replace(tmp, salida)
    tiempos["encadenado y codificación"] = time.perf_counter() - ts
    print(f"  encadenado y codificación: {tiempos['encadenado y codificación']:.1f} s")
    print(f"  → {salida}")
    return salida, tiempos


def cmd_render(a, r):
    formatos = [a.formato] if a.formato else [f for f in FORMATOS if os.path.isfile(ruta_pieza(r, f))]
    if not formatos:
        raise SystemExit("No hay piezas planeadas. Ejecuta antes: componer.py planear.")
    if not motion_disponible():
        aviso_motion_una_vez()
    for f in formatos:
        P, pieza = cargar_pieza(r, f)
        if not pieza.get("base"):
            raise SystemExit(f"La pieza {f} no tiene base.")
        ts = time.perf_counter()
        print(f"Render {f}{' (borrador)' if a.borrador else ''}…")
        render_formato(P, pieza, r, a.borrador)
        print(f"Total {f}: {time.perf_counter() - ts:.1f} s")
    return 0


# --- Verificar -------------------------------------------------------------------------------------------------------

def faststart(ruta):
    size = os.path.getsize(ruta)
    moov = mdat = None
    with open(ruta, "rb") as f:
        pos = 0
        while pos + 8 <= size:
            f.seek(pos)
            cab = f.read(8)
            sz = struct.unpack(">I", cab[:4])[0]
            tipo = cab[4:8]
            if sz == 1:
                sz = struct.unpack(">Q", f.read(8))[0]
            elif sz == 0:
                sz = size - pos
            if tipo == b"moov" and moov is None:
                moov = pos
            if tipo == b"mdat" and mdat is None:
                mdat = pos
            if sz < 8:
                break
            pos += sz
    return moov is not None and mdat is not None and moov < mdat


def ffprobe(ruta):
    r = k.ejecutar(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", ruta])
    return json.loads(r.stdout)


def ebur(ruta):
    r = k.ejecutar(["ffmpeg", "-hide_banner", "-nostats", "-i", ruta, "-filter_complex", "ebur128=peak=true",
                    "-f", "null", "-"])
    txt = r.stderr
    i = re.findall(r"I:\s+(-?[\d.]+)\s+LUFS", txt)
    pos = txt.rfind("True peak:")
    tp = re.search(r"Peak:\s+(-?[\d.]+)\s+dBFS", txt[pos:]) if pos >= 0 else None
    return (float(i[-1]) if i else None), (float(tp.group(1)) if tp else None)


def hoja_revision(ruta, pieza, salida, tmp):
    from PIL import Image, ImageDraw, ImageFont
    thumbs = []
    for bl in pieza["bloques"]:
        t = (bl["inicio"] + bl["fin"]) / 2
        png = os.path.join(tmp, f"{bl['id']}.png")
        k.ejecutar(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", ruta,
                    "-frames:v", "1", png])
        thumbs.append((bl, t, png))
    try:
        fuente = ImageFont.truetype(fuente_respaldo(), 20)
    except (OSError, SystemExit):
        fuente = ImageFont.load_default()
    caja_w, caja_h, cols = 300, 420, min(5, len(thumbs))
    filas = math.ceil(len(thumbs) / cols)
    lienzo = Image.new("RGB", (cols * caja_w, filas * caja_h), (240, 240, 240))
    dib = ImageDraw.Draw(lienzo)
    for n, (bl, t, png) in enumerate(thumbs):
        im = Image.open(png).convert("RGB")
        im.thumbnail((caja_w - 10, caja_h - 60))
        x, y = (n % cols) * caja_w, (n // cols) * caja_h
        lienzo.paste(im, (x + (caja_w - im.width) // 2, y + 5))
        dib.text((x + 8, y + caja_h - 50), f"{bl['id']} · {bl['rol']}", fill=(20, 20, 20), font=fuente)
        dib.text((x + 8, y + caja_h - 25), f"t={t:.2f} s · {bl['fin'] - bl['inicio']:.1f} s", fill=(60, 60, 60), font=fuente)
    lienzo.save(salida, "JPEG", quality=85)


def cmd_verificar(a, r):
    fallos_totales = 0
    formatos = [a.formato] if a.formato else [f for f in FORMATOS if os.path.isfile(ruta_pieza(r, f))]
    for f in formatos:
        P, pieza = cargar_pieza(r, f)
        ruta = os.path.join(r.campana_dir, "montaje", slug(f), "borrador.mp4") if a.borrador else pieza["salida"]["final"]
        print(f"\nVerificación {f} · {ruta}")
        if not os.path.isfile(ruta):
            print(f"  FALLO: no existe {ruta}")
            fallos_totales += 1
            continue
        fallos = []
        avisos = []
        W, H = dims(f, a.borrador)
        p = ffprobe(ruta)
        vid = next((s for s in p["streams"] if s.get("codec_type") == "video"), {})
        aud = next((s for s in p["streams"] if s.get("codec_type") == "audio"), {})
        dur = float(p["format"].get("duration", 0))
        print(f"  tamaño {vid.get('width')}x{vid.get('height')} (esperado {W}x{H}) · fps {vid.get('r_frame_rate')} · "
              f"duración {dur:.3f} s (pieza {pieza['duracion']:.3f} s)")
        print(f"  video {vid.get('codec_name')} {vid.get('profile')} {vid.get('pix_fmt')} SAR {vid.get('sample_aspect_ratio')} · "
              f"audio {aud.get('codec_name')} {aud.get('sample_rate')} Hz {aud.get('channels')} ch")
        if (vid.get("width"), vid.get("height")) != (W, H):
            fallos.append("tamaño distinto del esperado")
        if vid.get("r_frame_rate") not in ("30/1", "30000/1001") and str(vid.get("r_frame_rate")) != "30/1":
            fallos.append(f"fps {vid.get('r_frame_rate')} (se esperaba 30)")
        if abs(dur - pieza["duracion"]) > 0.1:
            fallos.append(f"duración {dur:.3f} s frente a {pieza['duracion']:.3f} s (±0,1)")
        if vid.get("codec_name") != "h264" or vid.get("profile") != "High":
            fallos.append("el vídeo no es H.264 High")
        if vid.get("pix_fmt") != "yuv420p":
            fallos.append("pix_fmt distinto de yuv420p")
        if aud.get("codec_name") != "aac" or str(aud.get("sample_rate")) != "48000":
            fallos.append("audio no es AAC a 48 kHz")
        if not faststart(ruta):
            fallos.append("sin +faststart (moov al final)")
        I, TP = ebur(ruta)
        print(f"  LUFS integrado {I} · pico verdadero {TP} dBTP")
        if I is None or not (-15 <= I <= -13):
            fallos.append(f"LUFS integrado {I} fuera de −15…−13")
        if TP is None or TP > -1:
            fallos.append(f"pico verdadero {TP} por encima de −1 dBTP")
        bd = k.ejecutar(["ffmpeg", "-hide_banner", "-i", ruta, "-vf", "blackdetect=d=0.5:pix_th=0.10", "-an",
                         "-f", "null", "-"]).stderr
        for ini, fin, d in re.findall(r"black_start:([\d.]+) black_end:([\d.]+) black_duration:([\d.]+)", bd):
            avisos.append(f"negro de {float(d):.2f} s entre {float(ini):.2f} y {float(fin):.2f} s")
        fd = k.ejecutar(["ffmpeg", "-hide_banner", "-i", ruta, "-vf", "freezedetect=n=-60dB:d=0.5", "-an",
                         "-f", "null", "-"]).stderr
        motion_bloques = [bl for bl in pieza["bloques"] if bl["rol"] in ("gancho", "problema", "oferta", "cta")]
        for ini, fin in re.findall(r"freeze_start: ([\d.]+).*?freeze_end: ([\d.]+)", fd, re.S):
            ini, fin = float(ini), float(fin)
            en_clip = [bl["id"] for bl in pieza["bloques"] if bl not in motion_bloques and
                       ini < bl["fin"] and fin > bl["inicio"]]
            if en_clip:
                avisos.append(f"congelado de {fin - ini:.2f} s entre {ini:.2f} y {fin:.2f} s dentro de {', '.join(en_clip)} (no previsto)")
        tmp = os.path.join(r.campana_dir, "montaje", slug(f), "_revision_tmp")
        os.makedirs(tmp, exist_ok=True)
        try:
            hoja_revision(ruta, pieza, os.path.join(r.campana_dir, "montaje", slug(f), "revision.jpg"), tmp)
            print(f"  hoja: {os.path.join(r.campana_dir, 'montaje', slug(f), 'revision.jpg')}")
        except RuntimeError as e:
            fallos.append(f"no pude hacer la hoja de revisión ({e})")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        for av in avisos:
            print(f"  AVISO: {av}")
        for fa in fallos:
            print(f"  FALLO: {fa}")
        if not fallos:
            print("  OK: sin fallos" + (f" ({len(avisos)} avisos)" if avisos else ""))
        fallos_totales += len(fallos)
    return 1 if fallos_totales else 0


def main():
    ap = argparse.ArgumentParser(description="Fase 3: montaje de la pieza (planear, render, verificar).")
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--cliente", required=True)
    comun.add_argument("--campaña", required=True)
    sub = ap.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("planear", parents=[comun], help="genera pieza.json por formato")
    p.add_argument("--formatos", help="lista separada por comas (por defecto, los del guion)")
    p.add_argument("--musica", default="auto", help="auto | ninguna | RUTA")
    p.add_argument("--subtitulos", choices=["si", "no"], default="si")
    p.add_argument("--subtitulos-en-motion", action="store_true",
                   help="mantener los subtítulos también en los bloques de motion con texto (por defecto se ocultan)")
    p.add_argument("--duracion", default="objetivo", choices=["objetivo", "voz"],
                   help="objetivo: cada bloque dura al menos su duracion_objetivo (la voz no se estira; la imagen sigue). voz: el bloque dura lo que su voz.")
    p.add_argument("--transicion", default="fundido", choices=[t for t in TRANSICIONES if t != "barrido"])
    rd = sub.add_parser("render", parents=[comun], help="monta la pieza y exporta")
    rd.add_argument("--formato", help="un solo formato, p. ej. 9:16")
    rd.add_argument("--borrador", action="store_true", help="mitad de resolución y CRF 23, en montaje/<f>/borrador.mp4")
    vf = sub.add_parser("verificar", parents=[comun], help="controles de calidad del final")
    vf.add_argument("--formato")
    vf.add_argument("--borrador", action="store_true")
    a = ap.parse_args()
    r = k.Rutas(a.cliente, a.campaña)
    try:
        if a.orden == "planear":
            return cmd_planear(a, r)
        if a.orden == "render":
            return cmd_render(a, r)
        return cmd_verificar(a, r)
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
