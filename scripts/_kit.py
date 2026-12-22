"""Utilidades comunes de la skill anuncio-desde-material (fase 1).

- Kit de edición: REELS_CODEX_KIT o, si falta, ~/.reels-codex (Python con faster-whisper y modelos Whisper).
- Rutas de cliente y campaña (clase Rutas).
- ffmpeg y ffprobe siempre con listas de argumentos (nunca shell=True).
- Transcripción en español con faster-whisper, en CPU (int8), con caché por archivo.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata

for _s in (sys.stdout, sys.stderr):  # la consola de Windows no es UTF-8 por defecto
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

EXT_VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".m2ts", ".3gp", ".mpg", ".mpeg", ".wmv", ".flv"}
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".aiff", ".aif"}
EXT_IMAGEN = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".gif", ".bmp", ".tif", ".tiff"}

_modelos = {}


# --- Kit de edición -------------------------------------------------------------------------------------------------

def ruta_kit():
    base = os.environ.get("REELS_CODEX_KIT") or os.path.join(os.path.expanduser("~"), ".reels-codex")
    return os.path.abspath(os.path.expanduser(base))


def python_kit():
    base = ruta_kit()
    for r in (os.path.join(base, "python", "bin", "python3"), os.path.join(base, "python", "bin", "python"),
              os.path.join(base, "python", "Scripts", "python.exe")):
        if os.path.isfile(r):
            return r
    return None


def node_kit():
    """Node: el del sistema (PATH) o el que indique kit.json del kit. None si no hay."""
    n = shutil.which("node")
    if n:
        return n
    c = (leer_json(os.path.join(ruta_kit(), "kit.json"), {}) or {}).get("node")
    return c if c and os.path.isfile(c) else None


def modelo_whisper(nombre):
    """Carpeta del modelo: una ruta o un nombre dentro de <kit>/modelos (turbo → whisper-large-v3-turbo)."""
    if os.path.isdir(nombre):
        return os.path.abspath(nombre)
    carpeta = os.path.join(ruta_kit(), "modelos")
    for candidato in (nombre, f"whisper-large-v3-{nombre}", f"whisper-{nombre}"):
        ruta = os.path.join(carpeta, candidato)
        if os.path.isdir(ruta):
            return ruta
    raise SystemExit(f"No encuentro el modelo «{nombre}» en {carpeta}. Pasa --modelo con una carpeta válida.")


# --- Programas externos ---------------------------------------------------------------------------------------------

def ejecutar(args):
    """Lanza un programa con lista de argumentos. Si falla, lanza RuntimeError con el final del error."""
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"Falló «{args[0]}» (código {r.returncode}): {r.stderr.strip()[-500:]}")
    return r


def _num(x):
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _rotacion(s):
    rot = 0
    try:
        rot = int(float(s.get("tags", {}).get("rotate", 0)))
    except (TypeError, ValueError):
        pass
    for sd in s.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    return abs(rot) % 360


def _fps(texto):
    try:
        a, b = (float(x) for x in texto.split("/"))
        return round(a / b, 3) if b else None
    except (AttributeError, ValueError):
        return None


def info_medio(ruta):
    """ffprobe: dimensiones efectivas (con la rotación aplicada), duración, fps, códecs y si tiene audio."""
    datos = json.loads(ejecutar(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", ruta]).stdout)
    fmt = datos.get("format", {})
    streams = datos.get("streams", [])
    vids = [s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1]
    auds = [s for s in streams if s.get("codec_type") == "audio"]
    info = {"duracion_s": _num(fmt.get("duration")), "tiene_audio": bool(auds),
            "codec_audio": auds[0].get("codec_name") if auds else None,
            "fecha_creacion": fmt.get("tags", {}).get("creation_time"),
            "ancho": None, "alto": None, "fps": None, "rotacion": 0, "codec_video": None}
    if vids:
        v = vids[0]
        rot = _rotacion(v)
        w, h = int(v.get("width", 0) or 0), int(v.get("height", 0) or 0)
        if rot in (90, 270):
            w, h = h, w
        info.update(ancho=w or None, alto=h or None, rotacion=rot, codec_video=v.get("codec_name"), fps=_fps(v.get("r_frame_rate")))
        if info["duracion_s"] is None:
            info["duracion_s"] = _num(v.get("duration"))
    return info


# --- Ficheros y JSON ------------------------------------------------------------------------------------------------

def sha1_de(ruta):
    h = hashlib.sha1()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def leer_json(ruta, defecto=None):
    if not os.path.isfile(ruta):
        return defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def guardar_json(ruta, datos):
    os.makedirs(os.path.dirname(os.path.abspath(ruta)), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
        f.write("\n")


def normalizar(texto):
    """Minúsculas y sin tildes, para comparar palabras."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFD", str(texto).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def fmt_seg(t):
    t = float(t or 0)
    return f"{int(t // 60)}:{t % 60:05.2f}"


def orientacion(w, h):
    if not w or not h:
        return None
    if abs(w - h) <= 0.02 * max(w, h):
        return "cuadrado"
    return "vertical" if h > w else "horizontal"


class Rutas:
    """Rutas de un cliente y, si se indica, de una campaña dentro de la estructura acordada."""

    def __init__(self, cliente, campana=None):
        self.cliente = os.path.abspath(os.path.expanduser(cliente))
        self.nombre_cliente = os.path.basename(self.cliente)
        self.marca = os.path.join(self.cliente, "marca")
        self.banco = os.path.join(self.cliente, "banco")
        self.catalogo_json = os.path.join(self.banco, "catalogo.json")
        self.catalogo_md = os.path.join(self.banco, "catalogo.md")
        self.hojas_banco = os.path.join(self.banco, "hojas")
        self.campana = campana
        if campana:
            if campana in ("", ".", "..") or os.sep in campana or (os.altsep and os.altsep in campana):
                raise SystemExit(f"Nombre de campaña no válido: «{campana}»")
            self.campana_dir = os.path.join(self.cliente, "campañas", campana)
            self.entrada = os.path.join(self.campana_dir, "entrada")
            self.trabajo = os.path.join(self.campana_dir, "trabajo")
            self.proxies = os.path.join(self.trabajo, "proxies")
            self.transcripciones = os.path.join(self.trabajo, "transcripciones")
            self.segmentos = os.path.join(self.trabajo, "segmentos")
            self.inventario = os.path.join(self.trabajo, "inventario.json")
            self.brief = os.path.join(self.campana_dir, "brief.json")
            self.borrador = os.path.join(self.campana_dir, "brief-borrador.md")

    def rel(self, ruta):
        """Ruta relativa a la carpeta del cliente, con barras normales (para los JSON)."""
        return os.path.relpath(ruta, self.cliente).replace(os.sep, "/")


def cargar_inventario(r):
    inv = leer_json(r.inventario)
    if inv is None:
        raise SystemExit(f"No existe {r.inventario}. Ejecuta antes ingesta.py.")
    return inv


# --- Transcripción --------------------------------------------------------------------------------------------------

def cargar_whisper(nombre):
    if nombre not in _modelos:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise SystemExit("Falta faster-whisper: lanza el script con el Python del kit (REELS_CODEX_KIT).")
        ruta = modelo_whisper(nombre)
        print(f"Cargando Whisper «{nombre}» (int8, CPU)…", flush=True)
        _modelos[nombre] = WhisperModel(ruta, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    return _modelos[nombre]


def transcribir_medio(origen, salida, id_, archivo, duracion, modelo="turbo"):
    """Transcribe en español con tiempos por palabra. Guarda <salida>.json y <salida>.txt. Si ya existe, no repite nada."""
    if os.path.isfile(salida):
        return leer_json(salida)
    t0 = time.time()
    m = cargar_whisper(modelo)
    segs, info = m.transcribe(origen, language="es", word_timestamps=True, vad_filter=True, beam_size=5,
                              condition_on_previous_text=False)
    segmentos, palabras = [], []
    for s in segs:
        segmentos.append({"inicio": round(s.start, 2), "fin": round(s.end, 2), "texto": s.text.strip()})
        for w in s.words or []:
            if w.word.strip():
                palabras.append({"w": w.word.strip(), "inicio": round(w.start, 3), "fin": round(w.end, 3),
                                 "p": round(w.probability, 3)})
    datos = {"id": id_, "archivo": archivo, "duracion_s": duracion, "modelo": modelo, "idioma": info.language,
             "texto": " ".join(x["texto"] for x in segmentos), "segmentos": segmentos, "palabras": palabras}
    guardar_json(salida, datos)
    with open(os.path.splitext(salida)[0] + ".txt", "w", encoding="utf-8") as f:
        f.write(datos["texto"] + "\n")
    print(f"  transcrito {archivo}: {len(palabras)} palabras en {time.time() - t0:.1f} s", flush=True)
    return datos
