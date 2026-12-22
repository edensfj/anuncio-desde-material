"""Fase 3 · Motion graphics: plantillas HTML dibujadas fotograma a fotograma (window.seek(t)).

  python motion.py base     --pieza P.json --indice i --salida X.mp4
  python motion.py superior --pieza P.json --salida X.mov
  python motion.py muestra  --plantilla N --formato 9:16 --marca M.json --salida X.png [--t 1.6] [--datos JSON]
  python motion.py fuentes  --cliente DIR

base: dibuja base[i] (tipo motion) como MP4 opaco con el tamaño, los fps y la duración fin − inicio.
superior: dibuja toda la capa superior (cartelas, logo y subtítulos) como MOV ProRes 4444 con alfa.
muestra: un fotograma fijo de una plantilla, para revisarla con Read.
fuentes: baja de Google Fonts las tipografías libres de marca-inferida.json a marca/fuentes/ y las apunta.

Los fotogramas los dibuja scripts/render_motion.cjs con el navegador del kit y los pasa a ffmpeg por tubería.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

import _kit as k

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(SCRIPTS)
PLANTILLAS = os.path.join(SKILL, "plantillas")
RENDER = os.path.join(SCRIPTS, "render_motion.cjs")

FORMATOS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
# Zona segura por defecto (fracción del alto para arriba/abajo, del ancho para los lados); la pieza trae la suya.
ZONA_DEF = {"9:16": {"arriba": 0.10, "abajo": 0.18, "lados": 0.06}, "1:1": {"arriba": 0.08, "abajo": 0.10, "lados": 0.06},
            "4:5": {"arriba": 0.08, "abajo": 0.12, "lados": 0.06}, "16:9": {"arriba": 0.05, "abajo": 0.05, "lados": 0.05}}
PALETA_DEF = {"primario": "#2b5b84", "secundario": "#1d3f5e", "acento": "#ffd343", "fondo": "#ffffff", "texto": "#1a1a1a"}
PESOS_DEF = {"titulos": 800, "cuerpo": 400}
ALIAS_GOOGLE = {"source sans pro": "Source Sans 3"}   # nombres antiguos que Google ya no sirve tal cual
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MIME_IMG = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
            ".svg": "image/svg+xml", ".gif": "image/gif", ".ico": "image/x-icon"}
FORMATO_FUENTE = {".woff2": "woff2", ".woff": "woff", ".ttf": "truetype", ".otf": "opentype"}

# Datos de ejemplo (ficticios) para la muestra de cada plantilla.
DEMO = {
    "titulos-escalonados": {"lineas": ["¿Tu calentador", "no enciende?", "Lo revisamos hoy"], "destacar": [1], "fondo": "primario"},
    "palabra-clave": {"antes": "Mantenimiento para", "palabra": "calentadores", "despues": "de gas"},
    "lista-check": {"titulo": "Incluye", "items": ["Revisión completa", "Limpieza del quemador", "Garantía de seis meses"]},
    "cifra-oferta": {"valor": "$150.000", "etiqueta": "revisión completa", "nota": "Precio de ejemplo"},
    "cta-final": {"titulo": "Agenda tu visita", "subtitulo": "Atendemos esta semana", "boton": "Pedir cita"},
    "cartela-inferior": {"titulo": "Revisión completa", "subtitulo": "en una sola visita"},
    "transicion-barrido": {},
}


def fallo(msg):
    raise SystemExit(f"Error: {msg}")


# --- Marca ------------------------------------------------------------------------------------------------------------

def normalizar_marca(m, base=None):
    """Acepta la marca de la pieza (objetos) y la de marca-inferida.json (texto + tipografias.archivos).
    Devuelve siempre: paleta, tipografias.{titulos,cuerpo}={familia,archivo,peso}, logo (ruta absoluta o None), contacto."""
    m = m or {}
    paleta = dict(PALETA_DEF)
    for kk, v in (m.get("paleta") or {}).items():
        if v:
            paleta[kk] = v
    tip_raw = m.get("tipografias") or {}
    archivos = tip_raw.get("archivos") or {}
    tip = {}
    for rol, peso in PESOS_DEF.items():
        v = tip_raw.get(rol)
        f = dict(v) if isinstance(v, dict) else {"familia": v, "archivo": None, "peso": peso}
        f.setdefault("peso", peso)
        extra = archivos.get(rol) or {}
        if not f.get("archivo") and extra.get("archivo"):
            f["archivo"] = extra["archivo"]
            f["peso"] = extra.get("peso", f["peso"])
        if f.get("archivo") and not os.path.isabs(f["archivo"]) and base:
            f["archivo"] = os.path.join(base, f["archivo"])
        tip[rol] = f
    logo = m.get("logo")
    if isinstance(logo, dict):
        logo = logo.get("archivo")
    if logo and not os.path.isabs(logo) and base:
        logo = os.path.join(base, logo)
    return {"nombre": m.get("nombre") or "", "paleta": paleta, "tipografias": tip, "logo": logo or None,
            "contacto": m.get("contacto") or {}}


def marca_de_archivo(ruta):
    m = k.leer_json(ruta)
    if m is None:
        fallo(f"No existe la marca «{ruta}».")
    # marca-inferida.json vive en <cliente>/marca/: sus rutas relativas salen de <cliente>
    base = os.path.dirname(os.path.dirname(os.path.abspath(ruta)))
    return normalizar_marca(m, base)


def _data_uri(ruta, mime):
    with open(ruta, "rb") as f:
        return f"data:{mime};base64," + base64.b64encode(f.read()).decode("ascii")


def css_fuentes(marca):
    """@font-face con las fuentes en base64 (la página se carga con setContent, sin rutas de archivo)."""
    css, faltan = "", []
    for rol, nombre in (("titulos", "PZ Titulos"), ("cuerpo", "PZ Cuerpo")):
        f = marca["tipografias"][rol]
        arch = f.get("archivo")
        ext = os.path.splitext(arch or "")[1].lower()
        if arch and os.path.isfile(arch) and ext in FORMATO_FUENTE:
            css += (f'@font-face{{font-family:"{nombre}";src:url({_data_uri(arch, "font/" + ext[1:])}) '
                    f'format("{FORMATO_FUENTE[ext]}");font-weight:100 900;font-style:normal;font-display:block}}')
        else:
            faltan.append(rol)
            print(f"AVISO: no hay archivo de fuente para {rol} ({f.get('familia') or 'sin nombre'}): "
                  "se usa sans-serif del sistema. Ejecuta «motion.py fuentes» o aporta la fuente.", flush=True)
    return css, faltan


def logo_src(marca):
    ruta = marca.get("logo")
    if not ruta or not os.path.isfile(ruta):
        if ruta:
            print(f"AVISO: no encuentro el logo «{ruta}»: la pieza sale sin logo.", flush=True)
        return None
    mime = MIME_IMG.get(os.path.splitext(ruta)[1].lower())
    if not mime:
        print(f"AVISO: formato de logo no soportado «{ruta}».", flush=True)
        return None
    return _data_uri(ruta, mime)


_LIN = [((c / 255) / 12.92) if c / 255 <= 0.03928 else (((c / 255) + 0.055) / 1.055) ** 2.4 for c in range(256)]


def luminancia_logo(ruta):
    """Luminancia relativa media (WCAG, 0–1) de los píxeles opacos del logo; None si no hay logo legible.
    Se compara con el fondo donde va el logo (en el navegador: PZ.placaLogo)."""
    if not ruta or not os.path.isfile(ruta):
        return None
    try:
        from PIL import Image
        im = Image.open(ruta).convert("RGBA")
        im.thumbnail((160, 160))
        total, n = 0.0, 0
        for r, g, b, a in im.getdata():
            if a < 128:
                continue
            total += 0.2126 * _LIN[r] + 0.7152 * _LIN[g] + 0.0722 * _LIN[b]
            n += 1
        return round(total / n, 5) if n else None
    except (OSError, ValueError):
        return None


def formato_de(nombre, zona=None, ancho=None, alto=None):
    clave = str(nombre).replace("x", ":").strip()
    if clave not in FORMATOS:
        fallo(f"Formato «{nombre}» no válido (usa 9:16, 1:1, 4:5 o 16:9).")
    w, h = FORMATOS[clave]
    return {"nombre": clave, "ancho": int(ancho or w), "alto": int(alto or h), "zona": zona or ZONA_DEF[clave]}


# --- Composición del HTML ---------------------------------------------------------------------------------------------

def _json_seguro(v):
    return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")


def componer_html(plantilla, marca, fmt, duracion, datos, fondo=None):
    ruta = os.path.join(PLANTILLAS, plantilla + ".html")
    if not os.path.isfile(ruta):
        disponibles = sorted(x[:-5] for x in os.listdir(PLANTILLAS) if x.endswith(".html"))
        fallo(f"No existe la plantilla «{plantilla}». Disponibles: {', '.join(disponibles)}.")
    with open(ruta, encoding="utf-8") as f:
        plant = f.read()
    with open(os.path.join(PLANTILLAS, "nucleo.css"), encoding="utf-8") as f:
        css_nucleo = f.read()
    with open(os.path.join(PLANTILLAS, "nucleo.js"), encoding="utf-8") as f:
        js_nucleo = f.read()
    fuentes, _ = css_fuentes(marca)
    pesos = {rol: int(marca["tipografias"][rol].get("peso") or PESOS_DEF[rol]) for rol in PESOS_DEF}
    raiz = (f":root{{--f-titulos:\"PZ Titulos\",sans-serif;--f-cuerpo:\"PZ Cuerpo\",sans-serif;"
            f"--w-titulos:{pesos['titulos']};--w-cuerpo:{pesos['cuerpo']}}}")
    estilo = (f"<style>{fuentes}{raiz}#pieza{{width:{fmt['ancho']}px;height:{fmt['alto']}px}}"
              f"html,body{{background:{fondo or 'transparent'}}}{css_nucleo}</style>")
    contacto = {kk: (marca.get("contacto") or {}).get(kk) for kk in ("telefono", "whatsapp", "email", "web", "direccion")}
    globales = {
        "PZ_FORMATO": {"nombre": fmt["nombre"], "ancho": fmt["ancho"], "alto": fmt["alto"], "zona": fmt["zona"]},
        "PZ_MARCA": {"nombre": marca.get("nombre"), "paleta": marca["paleta"], "contacto": contacto,
                     "logo_src": logo_src(marca), "logo_lum": luminancia_logo(marca.get("logo")), "pesos": pesos},
        "PZ_DATOS": {"duracion": float(duracion), "datos": datos},
    }
    script = "<script>" + "".join(f"window.{nombre}={_json_seguro(v)};" for nombre, v in globales.items()) + \
             "</script><script>" + js_nucleo + "</script>"
    if "<!--NUCLEO_CSS-->" not in plant or "<!--NUCLEO_JS-->" not in plant:
        fallo(f"La plantilla «{plantilla}» no tiene los marcadores del núcleo.")
    return plant.replace("<!--NUCLEO_CSS-->", estilo).replace("<!--NUCLEO_JS-->", script)


def agrupar(palabras, maximo, pausa=0.6):
    """Grupos de hasta «maximo» palabras; un hueco mayor de «pausa» s también corta el grupo."""
    pals = sorted([p for p in (palabras or []) if str(p.get("texto", "")).strip()], key=lambda p: p["t0"])
    grupos, cur = [], []
    for p in pals:
        if cur and (len(cur) >= maximo or p["t0"] - cur[-1]["t1"] > pausa):
            grupos.append(cur)
            cur = []
        cur.append(p)
    if cur:
        grupos.append(cur)
    out = []
    for i, g in enumerate(grupos):
        fin = g[-1]["t1"] + 0.15
        if i + 1 < len(grupos):
            fin = min(fin, grupos[i + 1][0]["t0"])
        out.append({"ini": round(g[0]["t0"], 3), "fin": round(max(fin, g[-1]["t1"]), 3),
                    "palabras": [{"t0": p["t0"], "t1": p["t1"], "texto": str(p["texto"])} for p in g]})
    return out


# --- Dibujo -----------------------------------------------------------------------------------------------------------

def dibujar(html, salida, fmt, duracion, fps, modo, intervalos=None, t=None):
    node = k.node_kit() or shutil.which("node")
    if not node:
        fallo("No encuentro Node.js: hace falta para dibujar con el navegador del kit.")
    os.makedirs(os.path.dirname(os.path.abspath(salida)), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="motion-") as tmp:
        ruta_html = os.path.join(tmp, "pagina.html")
        with open(ruta_html, "w", encoding="utf-8") as f:
            f.write(html)
        args = [node, RENDER, "--html", ruta_html, "--salida", os.path.abspath(salida), "--ancho", str(fmt["ancho"]),
                "--alto", str(fmt["alto"]), "--fps", str(fps), "--modo", modo]
        if modo == "foto":
            args += ["--t", str(t)]
        else:
            args += ["--duracion", str(duracion)]
        if intervalos is not None:
            ruta_int = os.path.join(tmp, "intervalos.json")
            with open(ruta_int, "w", encoding="utf-8") as f:
                json.dump(intervalos, f)
            args += ["--intervalos", ruta_int]
        t0 = time.time()
        r = subprocess.run(args)
        if r.returncode:
            fallo(f"el dibujo ha fallado (código {r.returncode}). Mira el mensaje de arriba.")
    seg = time.time() - t0
    if modo == "foto":
        print(f"Tiempo final: {seg:.1f} s")
    else:
        print(f"Tiempo final: {seg:.1f} s para {duracion:.2f} s de vídeo ({seg / duracion:.2f} s de render por s)")


def _pieza(ruta):
    p = k.leer_json(ruta)
    if p is None:
        fallo(f"No existe la pieza «{ruta}».")
    return p


def _formato_pieza(p):
    nombre = p.get("formato") or "9:16"
    return formato_de(nombre, zona=p.get("zona_segura"), ancho=p.get("ancho"), alto=p.get("alto"))


def cmd_base(a):
    p = _pieza(a.pieza)
    els = p.get("base") or []
    if not (0 <= a.indice < len(els)):
        fallo(f"base[{a.indice}] no existe (la pieza tiene {len(els)} elementos en base).")
    el = els[a.indice]
    if el.get("tipo") != "motion":
        fallo(f"base[{a.indice}] es de tipo «{el.get('tipo')}»: motion.py base solo dibuja elementos motion.")
    dur = round(float(el["fin"]) - float(el["inicio"]), 4)
    if dur <= 0:
        fallo(f"base[{a.indice}] tiene duración {dur} s.")
    fmt = _formato_pieza(p)
    marca = normalizar_marca(p.get("marca"))
    html = componer_html(el["plantilla"], marca, fmt, dur, el.get("datos") or {})
    print(f"Dibujando base[{a.indice}] «{el['plantilla']}»: {fmt['ancho']}×{fmt['alto']}, {p.get('fps', 30)} fps, {dur:.2f} s")
    dibujar(html, a.salida, fmt, dur, p.get("fps", 30), "opaco")


def cmd_superior(a):
    p = _pieza(a.pieza)
    fmt = _formato_pieza(p)
    marca = normalizar_marca(p.get("marca"))
    dur = float(p["duracion"])
    cartelas, logo, barridos = [], None, []
    for x in p.get("superior") or []:
        if x.get("tipo") == "cartela":
            if x.get("plantilla", "cartela-inferior") != "cartela-inferior":
                fallo(f"Cartela con plantilla «{x.get('plantilla')}»: en la capa superior solo va cartela-inferior.")
            cartelas.append({"inicio": x["inicio"], "fin": x["fin"], "datos": x.get("datos") or {}})
        elif x.get("tipo") == "logo":
            logo = {"inicio": x["inicio"], "fin": x["fin"], "datos": x.get("datos") or {}}
        elif x.get("tipo") == "barrido":
            barridos.append({"inicio": x["inicio"], "fin": x["fin"],
                             "pivote": (x.get("datos") or {}).get("pivote", (x["inicio"] + x["fin"]) / 2)})
        else:
            print(f"AVISO: capa superior de tipo «{x.get('tipo')}» no soportada: se ignora.", flush=True)
    subs = p.get("subtitulos") or {}
    grupos = []
    if subs.get("activo", True):
        grupos = agrupar(subs.get("palabras"), int(subs.get("max_palabras") or 4))
        # un grupo no sigue sobre un bloque de motion con texto (los subtítulos se ocultan allí)
        for g in grupos:
            for a0, _ in subs.get("ocultos") or []:
                if g["ini"] < a0 < g["fin"]:
                    g["fin"] = round(a0, 3)
    datos = {"cartelas": cartelas, "logo": logo, "barridos": barridos,
             "subtitulos": {"estilo": subs.get("estilo", "palabra-activa"), "grupos": grupos}}
    # Tramos con algo visible: fuera de ellos el render no fotografía nada (ver render_motion.cjs).
    intervalos = [[c["inicio"], c["fin"]] for c in cartelas] + [[b["inicio"], b["fin"]] for b in barridos]
    if logo:
        intervalos.append([logo["inicio"], logo["fin"]])
    intervalos += [[g["ini"], g["fin"]] for g in grupos]
    html = componer_html("superior", marca, fmt, dur, datos)
    print(f"Capa superior: {len(cartelas)} cartela(s), {len(barridos)} barrido(s), logo {'sí' if logo else 'no'}, "
          f"{len(grupos)} grupo(s) de subtítulos, {dur:.2f} s")
    dibujar(html, a.salida, fmt, dur, p.get("fps", 30), "alfa", intervalos=intervalos)


def cmd_muestra(a):
    fmt = formato_de(a.formato)
    marca = marca_de_archivo(a.marca)
    datos = dict(DEMO.get(a.plantilla, {}))
    if a.datos:
        try:
            datos.update(json.loads(a.datos))
        except json.JSONDecodeError as e:
            fallo(f"--datos no es JSON válido: {e}")
    t = float(a.t) if a.t is not None else 1.6
    dur = max(4.0, t + 1.0)
    fondo = "#6e6e6e" if a.plantilla == "cartela-inferior" else None   # la cartela es semitransparente: se ve sobre gris
    if a.plantilla == "superior":
        fondo = marca["paleta"]["primario"]   # la marca de agua va sobre el color de fondo de la pieza
    html = componer_html(a.plantilla, marca, fmt, dur, datos, fondo)
    print(f"Muestra «{a.plantilla}» en {fmt['nombre']} ({fmt['ancho']}×{fmt['alto']}) a t={t:.2f} s")
    dibujar(html, a.salida, fmt, dur, 30, "foto", t=t)


# --- Fuentes ----------------------------------------------------------------------------------------------------------

def descargar_familia(fam, carpeta, pesos=(400, 800)):
    """Baja de Google Fonts (API css2) los pesos pedidos en latín. Devuelve {peso: ruta}. Lanza error si no hay red."""
    url = ("https://fonts.googleapis.com/css2?family=" + urllib.parse.quote_plus(fam) +
           ":wght@" + ";".join(str(p) for p in pesos) + "&display=swap")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=25) as r:
        css = r.read().decode("utf-8", "replace")
    bloques = re.findall(r"/\*\s*([\w-]+)\s*\*/\s*@font-face\s*\{(.*?)\}", css, re.S)
    if not bloques:
        bloques = [("", b) for b in re.findall(r"@font-face\s*\{(.*?)\}", css, re.S)]
    elegidos = {}
    for subset, cuerpo in bloques:
        pm = re.search(r"font-weight:\s*(\d+)", cuerpo)
        um = re.search(r"url\((https://[^)]+)\)\s*format\('?(\w+)'?\)", cuerpo)
        if not pm or not um or int(pm.group(1)) not in pesos:
            continue
        peso = int(pm.group(1))
        if peso not in elegidos or subset == "latin":
            elegidos[peso] = (subset, um.group(1), um.group(2))
    if not elegidos:
        raise RuntimeError("la API no devolvió archivos de esa familia")
    os.makedirs(carpeta, exist_ok=True)
    base = re.sub(r"[^A-Za-z0-9]", "", fam)
    resultado, por_url = {}, {}
    for peso, (_, url_f, formato) in elegidos.items():
        # Las fuentes variables (p. ej. Source Sans 3) sirven el mismo archivo para todos los pesos: se baja una vez.
        if url_f in por_url:
            resultado[peso] = por_url[url_f]
            continue
        ext = {"woff2": "woff2", "woff": "woff", "truetype": "ttf", "opentype": "otf"}.get(formato, "woff2")
        destino = os.path.join(carpeta, f"{base}-{peso}.{ext}")
        if not os.path.isfile(destino):
            with urllib.request.urlopen(urllib.request.Request(url_f, headers={"User-Agent": UA}), timeout=25) as r:
                datos = r.read()
            with open(destino, "wb") as f:
                f.write(datos)
        por_url[url_f] = destino
        resultado[peso] = destino
    return resultado


def cmd_fuentes(a):
    cliente = os.path.abspath(os.path.expanduser(a.cliente))
    ruta = os.path.join(cliente, "marca", "marca-inferida.json")
    m = k.leer_json(ruta)
    if m is None:
        fallo(f"No existe {ruta}. Ejecuta antes marca.py proponer.")
    tip = m.get("tipografias") or {}
    libres, equiv = tip.get("libre") or {}, tip.get("equivalente_libre") or {}
    archivos = dict(tip.get("archivos") or {})
    carpeta = os.path.join(cliente, "marca", "fuentes")
    cache, cambios = {}, False
    for rol, peso in PESOS_DEF.items():
        actual = tip.get(rol)
        nombre = actual.get("familia") if isinstance(actual, dict) else actual
        if nombre and libres.get(rol):
            fam = nombre
        else:
            fam = equiv.get(rol)
        if not fam:
            print(f"AVISO: no hay fuente libre para {rol} («{nombre}»). Pregunta al usuario.", flush=True)
            continue
        fam = ALIAS_GOOGLE.get(fam.lower(), fam)
        previo = archivos.get(rol) or {}
        if previo.get("archivo") and os.path.isfile(previo["archivo"]) and previo.get("familia") == fam:
            print(f"{rol}: ya está «{fam}» en {previo['archivo']}")
            continue
        if m.get("confirmado") and previo.get("archivo"):
            print(f"{rol}: la marca está confirmada; no cambio la fuente ya elegida.")
            continue
        if fam not in cache:
            try:
                cache[fam] = descargar_familia(fam, carpeta)
                print(f"Descargada «{fam}»: {', '.join(os.path.basename(p) for p in cache[fam].values())}")
            except Exception as e:
                cache[fam] = None
                print(f"AVISO: no pude bajar «{fam}» ({e}). Sin red o sin esa familia: sigo con la fuente del sistema.",
                      flush=True)
        if not cache[fam]:
            continue
        if peso not in cache[fam]:
            print(f"AVISO: Google no ofrece «{fam}» con peso {peso}. Pregunta al usuario.", flush=True)
            continue
        archivos[rol] = {"familia": fam, "archivo": cache[fam][peso], "peso": peso}
        if isinstance(actual, dict):
            actual["archivo"] = cache[fam][peso]
            actual["peso"] = peso
        cambios = True
    if cambios:
        m["tipografias"] = dict(tip, archivos=archivos)
        k.guardar_json(ruta, m)
        print(f"Actualizado {ruta} (tipografias.archivos)")
    else:
        print("Nada que cambiar en marca-inferida.json")


# --- CLI --------------------------------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Motion graphics de la pieza (fase 3).")
    sub = ap.add_subparsers(dest="orden", required=True)
    b = sub.add_parser("base", help="dibuja un elemento motion de base")
    b.add_argument("--pieza", required=True)
    b.add_argument("--indice", type=int, required=True)
    b.add_argument("--salida", required=True)
    s = sub.add_parser("superior", help="dibuja la capa superior (alfa)")
    s.add_argument("--pieza", required=True)
    s.add_argument("--salida", required=True)
    mu = sub.add_parser("muestra", help="un fotograma de una plantilla")
    mu.add_argument("--plantilla", required=True)
    mu.add_argument("--formato", default="9:16")
    mu.add_argument("--marca", required=True)
    mu.add_argument("--salida", required=True)
    mu.add_argument("--t", type=float, default=None)
    mu.add_argument("--datos", default=None)
    f = sub.add_parser("fuentes", help="baja las fuentes libres de la marca")
    f.add_argument("--cliente", required=True)
    a = ap.parse_args()
    {"base": cmd_base, "superior": cmd_superior, "muestra": cmd_muestra, "fuentes": cmd_fuentes}[a.orden](a)


if __name__ == "__main__":
    main()
