"""Fase 2 · Marca desde la web (sin manual de marca).

  python marca.py leer     --cliente DIR --url URL [--url URL ...] [--max-paginas 6] [--canal kit|chrome]
  python marca.py proponer --cliente DIR [--forzar]
  python marca.py muestra  --cliente DIR
  python marca.py validar  --cliente DIR

leer: abre la home y hasta N páginas internas del mismo dominio (marca_web.cjs, con el navegador del kit). Guarda
  marca/web/<dominio>/ (capturas, paginas.json con datos crudos y texto.md) y descarga los logos a marca/logos/.
proponer: combina lo leído en marca/marca-inferida.json (borrador). No pisa valores ya rellenos salvo con --forzar,
  y nunca toca nada si el borrador está confirmado.
muestra: tablero visual marca/tablero-marca.png para revisar con Read y confirmar con el usuario.
validar: campos obligatorios y contraste. Sale con código 1 si falta algo obligatorio.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import collections
import glob
import html as html_mod
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
from PIL import Image

import _kit as k

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
CONTRASTE_MIN = 4.5  # WCAG AA para texto normal
VIAS_CONTACTO = ("telefono", "whatsapp", "email")
MANUAL = ("sector", "tono", "voz")  # los rellenan Claude y el usuario; proponer no los toca
ORIGEN_LOGO = {"header-svg": 0, "header-img": 1, "apple-touch-icon": 2, "favicon": 3, "og:image": 4}
GENERICAS = {"serif", "sans-serif", "system-ui", "monospace", "cursive", "fantasy", "inherit", "initial", "-apple-system",
             "blinkmacsystemfont", "ui-sans-serif", "ui-serif"}
# Fuentes de Google (libres). Si la web usa una de ellas, es libre tal cual.
GOOGLE_LIBRES = {
    "roboto", "open sans", "lato", "montserrat", "poppins", "inter", "raleway", "nunito", "nunito sans", "oswald",
    "playfair display", "merriweather", "lora", "source sans 3", "source sans pro", "pt sans", "ubuntu", "work sans",
    "rubik", "quicksand", "barlow", "noto sans", "outfit", "dm sans", "manrope", "ibm plex sans", "karla", "mulish",
    "josefin sans", "bebas neue", "archivo", "cabin", "fira sans", "heebo", "titillium web", "kanit", "prompt", "exo 2",
    "libre franklin", "dosis", "varela round",
}
# Sugerencias libres parecidas cuando la fuente original no lo es (no se descarga nada; es una propuesta).
EQUIVALENTE = {("sans", "titulos"): "Montserrat", ("sans", "cuerpo"): "Open Sans",
               ("serif", "titulos"): "Playfair Display", ("serif", "cuerpo"): "Merriweather"}
STOP_SERVICIOS = {"inicio", "home", "contacto", "contact", "nosotros", "about", "blog", "login", "ingresar", "carrito",
                  "menu", "menú", "buscar", "search", "español", "english", "idioma", "cookies", "aviso legal",
                  "política de privacidad", "privacy", "términos", "terms", "más", "more", "leer más", "ver más"}


# --- Utilidades de color y tipografía -----------------------------------------------------------------------------

def hex_de(css):
    """«rgb(r, g, b)» o «rgba(…)» → «#rrggbb». None si es transparente o no es un color."""
    m = re.match(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)", str(css or ""))
    if not m or (m.group(4) is not None and float(m.group(4)) < 0.5):
        return None
    return "#%02x%02x%02x" % tuple(int(round(float(m.group(i)))) for i in (1, 2, 3))


def luminancia(hx):
    def canal(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def contraste(a, b):
    """Relación de contraste WCAG entre dos colores hex."""
    la, lb = sorted([luminancia(a), luminancia(b)], reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


def color_texto_sobre(fondo):
    """Negro o blanco, el que mejor se lee sobre ese fondo."""
    return "#000000" if contraste("#000000", fondo) >= contraste("#ffffff", fondo) else "#ffffff"


def neutro(hx):
    r, g, b = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
    return max(r, g, b) - min(r, g, b) < 25


def primera_familia(fuente):
    """«'Montserrat', sans-serif» → ('Montserrat', False). «SourceSansProBold» → «Source Sans Pro».
    Devuelve (None, None) si solo hay genéricas."""
    serif = "serif" in str(fuente).lower() and "sans-serif" not in str(fuente).lower()
    for parte in str(fuente or "").split(","):
        nombre = parte.strip().strip("'\"").strip()
        if not nombre or nombre.lower() in GENERICAS:
            continue
        nombre = re.sub(r"(Bold|Regular|Light|Medium|Semibold|Black|Italic)$", "", nombre) or nombre
        nombre = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", nombre)
        return nombre, serif
    return None, None


def kmeans(px, n=6, iters=15):
    """k-means simple y determinista sobre píxeles RGB. Devuelve colores dominantes con su porcentaje."""
    if len(px) < n:
        return []
    rng = np.random.default_rng(0)
    c = px[rng.choice(len(px), n, replace=False)].copy()
    for _ in range(iters):
        lab = ((px[:, None, :] - c[None, :, :]) ** 2).sum(-1).argmin(1)
        for j in range(n):
            m = lab == j
            if m.any():
                c[j] = px[m].mean(0)
    cuenta = np.bincount(lab, minlength=n)
    return [{"hex": "#%02x%02x%02x" % tuple(int(round(v)) for v in c[j]), "porcentaje": round(100 * cuenta[j] / len(px), 1)}
            for j in np.argsort(-cuenta) if cuenta[j]]


def pixeles(ruta, ancho=160):
    im = Image.open(ruta)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        fondo = Image.new("RGB", im.size, (255, 255, 255))
        fondo.paste(im, mask=im.split()[-1])
        im = fondo
    else:
        im = im.convert("RGB")
    im = im.resize((ancho, max(1, round(im.height * ancho / im.width))))
    return np.asarray(im, dtype=np.float32).reshape(-1, 3)


# --- Datos de la web -----------------------------------------------------------------------------------------------

def cargar_webs(r):
    """Lecturas que tienen al menos una página leída correctamente."""
    webs = []
    for ruta in sorted(glob.glob(os.path.join(r.marca, "web", "*", "paginas.json"))):
        d = k.leer_json(ruta)
        if d and any(p.get("ok") for p in d.get("paginas", [])):
            webs.append(d)
    return webs


def paginas_ok(webs):
    for d in webs:
        for p in d["paginas"]:
            if p.get("ok") and p.get("datos"):
                yield d, p


def cmd_leer(a, r):
    node = k.node_kit()
    if not node:
        print("No encuentro Node.js (ni en el PATH ni en kit.json del kit). Revisa REELS_CODEX_KIT.")
        return 1
    for u in a.url:
        x = urlparse(u)
        if x.scheme not in ("http", "https") or not x.netloc:
            print(f"URL no válida: {u} (debe empezar por http:// o https://)")
            return 1
    os.makedirs(r.marca, exist_ok=True)
    cmd = [node, os.path.join(SCRIPTS, "marca_web.cjs"), "--cliente", r.cliente]
    for u in a.url:
        cmd += ["--url", u]
    cmd += ["--max-paginas", str(a.max_paginas), "--canal", a.canal]
    print("Leyendo la web del cliente (un sitio puede tardar uno o dos minutos)…", flush=True)
    try:
        rc = subprocess.run(cmd, timeout=60 * 30).returncode
    except subprocess.TimeoutExpired:
        print("Se agotó el tiempo leyendo la web.")
        return 1
    if rc != 0:
        print("No se pudo leer ninguna web. Mira el error de arriba.")
        return 1
    for d in cargar_webs(r):
        ok = sum(1 for p in d["paginas"] if p.get("ok"))
        print(f"  {d['dominio']}: {ok} de {len(d['paginas'])} páginas · logos: {len(d.get('logos', []))}")
    print(f"→ {os.path.join(r.marca, 'web')}  (texto.md para leer, capturas/ para mirar)")
    print("Siguiente: Claude lee texto.md y las capturas; después: marca.py proponer.")
    return 0


# --- Propuesta de marca --------------------------------------------------------------------------------------------

def elegir_logo(webs, cliente):
    candidatos = []
    for d in webs:
        for l in d.get("logos", []):
            if os.path.isfile(os.path.join(cliente, l["archivo"])):
                candidatos.append(l)
    candidatos.sort(key=lambda l: (ORIGEN_LOGO.get(l["origen"], 9), l["archivo"].lower().endswith(".ico")))
    if not candidatos:
        return None
    return {"archivo": candidatos[0]["archivo"], "origen": candidatos[0]["origen"], "url": candidatos[0]["url"],
            "variantes": [x["archivo"] for x in candidatos[1:6]]}


def elegir_paleta(webs, cliente, avisos):
    pesos = {k_: collections.Counter() for k_ in ("cta", "cta_texto", "cabecera", "fondo", "cuerpo", "titulo", "enlace")}
    fuentes_t = {"titulo": collections.Counter(), "cuerpo": collections.Counter()}  # clave: (familia, es_serif)
    capturas = []
    for d, p in paginas_ok(webs):
        if p["capturas"].get("escritorio"):
            capturas.append(os.path.join(cliente, p["capturas"]["escritorio"]["archivo"]))
        for e in p["datos"]["estilos"]:
            area = e.get("area") or 0
            rol = e["rol"]
            f, t = hex_de(e.get("fondo")), hex_de(e.get("texto"))
            if rol == "cta":
                if f:
                    pesos["cta"][f] += area
                    if t:
                        pesos["cta_texto"][(f, t)] += area
            elif rol in ("cabecera", "fondo"):
                if f:
                    pesos[rol][f] += area
            elif rol in pesos and t:
                pesos[rol][t] += area
            if rol in fuentes_t:  # «titulo» y «cuerpo» → claves de fuentes_t
                nombre, serif = primera_familia(e.get("fuente"))
                if nombre:
                    fuentes_t[rol][(nombre, serif)] += area or 1

    px = [pixeles(x) for x in capturas if os.path.isfile(x)]
    px = np.concatenate(px) if px else np.zeros((0, 3), dtype=np.float32)
    if len(px) > 60000:
        px = px[np.random.default_rng(0).choice(len(px), 60000, replace=False)]
    dominantes = kmeans(px)
    kmeans_hex = [x["hex"] for x in dominantes]

    def primero(lista, excluir=()):
        for hx in lista:
            if hx and hx not in excluir:
                return hx
        return None

    fondo = primero([h for h, _ in pesos["fondo"].most_common()]) or "#ffffff"
    texto = primero([h for h, _ in pesos["cuerpo"].most_common()] + [h for h, _ in pesos["titulo"].most_common()]) or color_texto_sobre(fondo)
    cta_fondos = [h for h, _ in pesos["cta"].most_common() if luminancia(h) < 0.9]
    primario = primero(cta_fondos) or primero([h for h, _ in pesos["cabecera"].most_common() if not neutro(h)
                                              and luminancia(h) < 0.9]) or primero(kmeans_hex, excluir=(fondo,))
    if not cta_fondos:
        avisos.append("No encontré botones de llamada a la acción; el color principal sale de la cabecera o de la captura. Confírmalo.")
    secundario = primero([h for h, _ in pesos["cabecera"].most_common()], excluir=(primario, fondo)) or \
        primero(kmeans_hex, excluir=(primario, fondo, texto))
    acento = primero([h for h, _ in pesos["enlace"].most_common()], excluir=(primario, texto, fondo, secundario)) or \
        primero(kmeans_hex, excluir=(primario, texto, fondo, secundario))
    paleta = {"primario": primario, "secundario": secundario, "acento": acento, "fondo": fondo, "texto": texto}

    if texto and fondo and contraste(texto, fondo) < CONTRASTE_MIN:
        avisos.append(f"Contraste texto/fondo {contraste(texto, fondo)}:1 por debajo de {CONTRASTE_MIN}:1 (texto {texto} sobre {fondo}).")
    if pesos["cta_texto"] and primario:
        pares = [(t, f) for (f, t), _ in pesos["cta_texto"].most_common() if f == primario]
        if pares and contraste(pares[0][0], primario) < CONTRASTE_MIN:
            avisos.append(f"Contraste del botón principal {contraste(pares[0][0], primario)}:1 (texto {pares[0][0]} sobre {primario}).")
    return paleta, [{"hex": x["hex"], "porcentaje": x["porcentaje"]} for x in dominantes], fuentes_t


def tipografias(fuentes_t, webs):
    enlaces_google = " ".join(g for d, p in paginas_ok(webs) for g in p["datos"].get("googleFonts", []))
    res = {"titulos": None, "cuerpo": None, "libre": {"titulos": None, "cuerpo": None},
           "equivalente_libre": {"titulos": None, "cuerpo": None}}
    for rol in ("titulos", "cuerpo"):
        clave = "titulo" if rol == "titulos" else "cuerpo"
        if not fuentes_t[clave]:
            continue
        (nombre, serif), _ = fuentes_t[clave].most_common(1)[0]
        libre = nombre.lower() in GOOGLE_LIBRES or nombre.lower().replace(" ", "+") in enlaces_google.lower()
        res[rol] = nombre
        res["libre"][rol] = libre
        res["equivalente_libre"][rol] = nombre if libre else EQUIVALENTE[("serif" if serif else "sans", rol)]
    return res


def contactos(webs, url_inicial):
    """Recoge cada dato de contacto con la URL de la página donde aparece (para «fuentes»)."""
    vistos = {"telefono": [], "whatsapp": [], "email": [], "redes": [], "direccion": []}
    for d, p in paginas_ok(webs):
        dat, url = p["datos"], p.get("url_final") or p["url"]
        c = dat["contacto"]
        for v in c.get("telefono", []):
            vistos["telefono"].append((v, url))
        for v in c.get("whatsapp", []):
            vistos["whatsapp"].append((v, url))
        for v in c.get("email", []):
            vistos["email"].append((v.strip(), url))
        for v in c.get("redes", []):
            vistos["redes"].append((v.rstrip("/"), url))
        for v in dat.get("direcciones", []):
            vistos["direccion"].append((v, url))
        for x in dat.get("jsonld", []):
            if x.get("telephone"):
                vistos["telefono"].append((str(x["telephone"]), url))
            if x.get("email"):
                vistos["email"].append((str(x["email"]).replace("mailto:", ""), url))
            dir_ = x.get("address")
            if isinstance(dir_, dict):
                dir_ = ", ".join(str(dir_[c_]) for c_ in ("streetAddress", "postalCode", "addressLocality", "addressCountry") if dir_.get(c_))
            if dir_:
                vistos["direccion"].append((str(dir_), url))
            same = x.get("sameAs") or []
            for s in (same if isinstance(same, list) else [same]):
                vistos["redes"].append((str(s).rstrip("/"), url))
    return vistos


def nombre_marca(webs):
    """og:site_name, luego JSON-LD, luego el título de la home (este último se marca para confirmar)."""
    for d, p in paginas_ok(webs):
        for clave in ("og:site_name", "application-name"):
            if p["datos"]["meta"].get(clave):
                return p["datos"]["meta"][clave], p.get("url_final") or p["url"], None
        for x in p["datos"].get("jsonld", []):
            tipo = str(x.get("@type", ""))
            if x.get("name") and ("Organization" in tipo or "LocalBusiness" in tipo):
                return str(x["name"]), p.get("url_final") or p["url"], None
        titulo = p["datos"].get("titulo", "")
        if titulo:
            return re.split(r"\s[|–—-]\s", titulo)[0].strip(), p.get("url_final") or p["url"], "nombre tomado del título de la página; confírmalo"
    return None, None, None


def servicios(webs):
    cands, vistos = [], set()
    for d, p in paginas_ok(webs):
        for texto in [x["texto"] for x in p["datos"]["nav"]] + p["datos"]["headings"]["h2"]:
            t = re.sub(r"^[^\wÁÉÍÓÚÑáéíóúñ¿¡]+", "", texto.strip())  # quita símbolos de menú (▼, ≡…)
            clave = t.lower()
            if not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3,}", t) or len(t) > 60 or clave in STOP_SERVICIOS or clave in vistos:
                continue
            if re.search(r"skip|close|cerrar|menu|menú", clave):
                continue
            vistos.add(clave)
            cands.append(t)
    return cands[:12]


def fusionar_valores(prev, nuevo, forzar, confirmado):
    """Lo ya rellenado no se pisa. Con --forzar se rehace lo automático, salvo si la marca está confirmada."""
    if not prev:
        return dict(nuevo)
    out = {}
    for clave, valor in nuevo.items():
        pv = prev.get(clave)
        if clave in MANUAL or clave in ("avisos", "paleta_dominante"):
            out[clave] = nuevo[clave] if clave in ("avisos", "paleta_dominante") else (pv if not vacio(pv) else valor)
        elif isinstance(valor, dict) and isinstance(pv, dict):
            sobre = forzar and not confirmado
            out[clave] = {sk: (sv if (sobre or vacio(pv.get(sk))) else pv.get(sk)) for sk, sv in valor.items()}
            for sk, sv in pv.items():
                out[clave].setdefault(sk, sv)
        else:
            out[clave] = valor if (vacio(pv) or (forzar and not confirmado)) else pv
    for clave, v in prev.items():
        out.setdefault(clave, v)
    out["confirmado"] = bool(prev.get("confirmado"))
    return out


def vacio(v):
    if v is None or v == "" or v == [] or v == {}:
        return True
    if isinstance(v, dict):
        return all(vacio(x) for x in v.values())
    return False


def cmd_proponer(a, r):
    webs = cargar_webs(r)
    if not webs:
        print("No hay lectura de la web. Ejecuta antes: marca.py leer --cliente ... --url ...")
        return 1
    if a.dominio:
        webs = [d for d in webs if re.sub(r"^www\.", "", d["dominio"]) == re.sub(r"^www\.", "", a.dominio.lower())]
        if not webs:
            print(f"No hay lectura del dominio «{a.dominio}». Revisa marca/web/.")
            return 1
    elif len(webs) > 1:
        print("Hay varias webs leídas: " + ", ".join(d["dominio"] for d in webs) + ". Elige una con --dominio.")
        return 1
    avisos = []
    paleta, dominantes, fuentes_t = elegir_paleta(webs, r.cliente, avisos)
    tipos = tipografias(fuentes_t, webs)
    if tipos["titulos"] is None:
        avisos.append("No encontré tipografía de títulos en la web. Pregunta al usuario.")
    logo = elegir_logo(webs, r.cliente)
    if logo is None:
        avisos.append("No encontré logo en la web. Pide el archivo al cliente.")
    base = webs[0]
    url_inicial = base["url_inicial"]
    dominio = re.sub(r"^www\.", "", base["dominio"])
    nombre, url_nombre, aviso_nombre = nombre_marca(webs)
    if aviso_nombre:
        avisos.append(aviso_nombre)
    cont = contactos(webs, url_inicial)
    origen = urlparse(url_inicial)
    contacto = {"telefono": None, "whatsapp": None, "email": None, "web": f"{origen.scheme}://{origen.netloc}/",
                "direccion": None, "redes": []}
    fuentes = []
    for campo, clave in (("telefono", "telefono"), ("whatsapp", "whatsapp"), ("email", "email"), ("direccion", "direccion")):
        if cont[clave]:
            contacto[campo] = cont[clave][0][0]
            fuentes.append({"dato": f"contacto.{campo}", "url": cont[clave][0][1]})
            distintos = sorted({v for v, _ in cont[clave]})
            if campo == "telefono" and len(distintos) > 1:
                avisos.append(f"Hay varios teléfonos en la web ({', '.join(distintos)}); confirma cuál usar.")
    contacto["redes"] = list(dict.fromkeys(v for v, _ in cont["redes"]))[:10]
    if cont["redes"]:
        fuentes.append({"dato": "contacto.redes", "url": cont["redes"][0][1]})
    if nombre:
        fuentes.append({"dato": "nombre", "url": url_nombre})
    home = next(((d, p) for d, p in paginas_ok(webs)), None)
    if home:
        fuentes.append({"dato": "paleta y tipografías", "url": home[1].get("url_final") or home[1]["url"]})
    if logo:
        fuentes.append({"dato": "logo", "url": logo["url"]})
    if not contacto["telefono"] and not contacto["whatsapp"] and not contacto["email"]:
        avisos.append("La web no muestra teléfono, WhatsApp ni email. Pídelos al usuario.")

    nuevo = {"version": 1, "nombre": nombre, "dominio": dominio, "sector": None, "servicios": servicios(webs),
             "paleta": paleta, "paleta_dominante": dominantes, "tipografias": tipos,
             "logo": logo, "contacto": contacto, "tono": None, "voz": None, "fuentes": fuentes,
             "avisos": avisos, "confirmado": False}
    ruta = os.path.join(r.marca, "marca-inferida.json")
    prev = k.leer_json(ruta)
    final = fusionar_valores(prev, nuevo, a.forzar, bool(prev and prev.get("confirmado")))
    if prev and prev.get("confirmado") and a.forzar:
        print("Aviso: la marca está confirmada; con --forzar solo se rellenan los campos vacíos.")
    k.guardar_json(ruta, final)
    print(f"→ {ruta}")
    print(f"Nombre: {final.get('nombre')} · dominio: {final.get('dominio')} · sector: {final.get('sector') or '(pendiente)'}")
    print(f"Paleta: {final['paleta']}")
    print(f"Tipografías: títulos {final['tipografias'].get('titulos')} · cuerpo {final['tipografias'].get('cuerpo')} · "
          f"libre sugerida: {final['tipografias']['equivalente_libre']}")
    print(f"Logo: {(final.get('logo') or {}).get('archivo')}")
    print(f"Servicios candidatos: {len(final.get('servicios') or [])} · redes: {len(final['contacto'].get('redes') or [])}")
    for av in final.get("avisos") or []:
        print(f"Aviso: {av}")
    print("Siguiente: Claude rellena sector, tono y servicios; luego marca.py muestra.")
    return 0


# --- Tablero y validación ------------------------------------------------------------------------------------------

def html_tablero(m, cliente):
    e = html_mod.escape
    pal = m.get("paleta") or {}
    tip = m.get("tipografias") or {}
    fuentes_g = sorted({x for x in [tip.get("titulos"), tip.get("cuerpo"), (tip.get("equivalente_libre") or {}).get("titulos"),
                                    (tip.get("equivalente_libre") or {}).get("cuerpo")] if x})
    enlace_fuentes = ""
    if fuentes_g:
        familias = "&".join("family=" + x.replace(" ", "+") + ":wght@400;700" for x in fuentes_g)
        enlace_fuentes = f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{familias}&display=swap">'
    logo = (m.get("logo") or {}).get("archivo")
    logo_html = (f'<img src="{Path(os.path.join(cliente, logo)).as_uri()}" alt="logo" style="max-height:110px;max-width:320px">'
                 if logo and os.path.isfile(os.path.join(cliente, logo)) else '<em>Sin logo encontrado</em>')
    muestras = "".join(
        f'<div class="sw"><div class="c" style="background:{e(hx)};color:{color_texto_sobre(hx)}">{e(rol)}</div>'
        f'<code>{e(hx)}</code></div>'
        for rol, hx in ((r_, pal.get(r_)) for r_ in ("primario", "secundario", "acento", "fondo", "texto")) if hx)
    primario = pal.get("primario") or "#444444"
    fondo = pal.get("fondo") or "#ffffff"
    texto = pal.get("texto") or "#000000"
    eq = tip.get("equivalente_libre") or {}
    tit = tip.get("titulos") or "sans-serif"
    cue = tip.get("cuerpo") or "sans-serif"
    contacto = m.get("contacto") or {}
    filas = [("Teléfono", contacto.get("telefono")), ("WhatsApp", contacto.get("whatsapp")), ("Email", contacto.get("email")),
             ("Web", contacto.get("web")), ("Dirección", contacto.get("direccion"))]
    contacto_html = "".join(f"<li><b>{e(a)}:</b> {e(b)}</li>" for a, b in filas if b)
    servicios_html = "".join(f"<li>{e(s)}</li>" for s in (m.get("servicios") or [])[:10]) or "<li><em>pendiente</em></li>"
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">{enlace_fuentes}
<style>
body{{margin:0;font-family:"{e(cue)}",sans-serif;background:{e(fondo)};color:{e(texto)};width:1200px}}
header{{padding:28px 40px;display:flex;align-items:center;gap:32px;border-bottom:4px solid {e(primario)}}}
h1{{font-family:"{e(tit)}",sans-serif;margin:0;font-size:44px}}
section{{padding:24px 40px}} h2{{font-size:14px;text-transform:uppercase;letter-spacing:.08em;margin:0 0 14px;opacity:.7}}
.sw{{display:inline-block;width:170px;margin:0 12px 12px 0;vertical-align:top}}
.c{{height:90px;border-radius:10px;display:flex;align-items:flex-end;padding:8px;box-sizing:border-box;font-size:13px;
border:1px solid #0002}} code{{font-size:13px}}
.t{{font-family:"{e(tit)}",sans-serif;font-size:40px;margin:0 0 8px}} .b{{font-family:"{e(cue)}",sans-serif;font-size:18px;line-height:1.5}}
.btn{{display:inline-block;margin-top:14px;padding:14px 26px;border-radius:8px;background:{e(primario)};
color:{color_texto_sobre(primario)};font-weight:700}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:28px}} ul{{margin:0;padding-left:18px;line-height:1.7}}
.nota{{font-size:12px;opacity:.6;padding:0 40px 24px}}
</style></head><body>
<header><div>{logo_html}</div><div><h1>{e(m.get('nombre') or 'Sin nombre')}</h1>
<div>{e(m.get('dominio') or '')} · sector: {e(m.get('sector') or 'pendiente')} · tono: {e(m.get('tono') or 'pendiente')}</div></div></header>
<section><h2>Paleta</h2>{muestras or '<em>Sin paleta</em>'}</section>
<section class="grid"><div><h2>Tipografías</h2>
<div class="t">Títulos: {e(tit)}</div><div class="b">Cuerpo: {e(cue)}</div>
<div style="margin-top:14px;font-size:14px;opacity:.8">Libre sugerida: títulos «{e(eq.get('titulos') or '—')}» · cuerpo «{e(eq.get('cuerpo') or '—')}»</div>
<div class="btn">Botón principal</div></div>
<div><h2>Contacto y servicios</h2><ul>{contacto_html or '<li><em>Sin contacto</em></li>'}</ul>
<h2 style="margin-top:18px">Servicios candidatos</h2><ul>{servicios_html}</ul></div></section>
<div class="nota">Borrador sin confirmar. Revisa colores, tipografías y contacto antes de usarlos.</div>
</body></html>"""


def cmd_muestra(a, r):
    m = k.leer_json(os.path.join(r.marca, "marca-inferida.json"))
    if m is None:
        print("No existe marca/marca-inferida.json. Ejecuta antes: marca.py proponer")
        return 1
    node = k.node_kit()
    if not node:
        print("No encuentro Node.js para renderizar el tablero.")
        return 1
    salida = os.path.join(r.marca, "tablero-marca.png")
    with tempfile.TemporaryDirectory() as tmp:
        ruta_html = os.path.join(tmp, "tablero.html")
        with open(ruta_html, "w", encoding="utf-8") as f:
            f.write(html_tablero(m, r.cliente))
        try:
            rc = subprocess.run([node, os.path.join(SCRIPTS, "captura_html.cjs"), "--html", ruta_html, "--salida", salida,
                                 "--ancho", "1200"], timeout=180).returncode
        except subprocess.TimeoutExpired:
            print("Se agotó el tiempo renderizando el tablero.")
            return 1
    if rc != 0:
        return 1
    print(f"→ {salida}")
    print("Revísalo con Read y confírmalo con el usuario. Después marca «confirmado»: true en marca-inferida.json.")
    return 0


def cmd_validar(a, r):
    ruta = os.path.join(r.marca, "marca-inferida.json")
    m = k.leer_json(ruta)
    if m is None:
        print(f"No existe {ruta}. Ejecuta antes: marca.py proponer")
        return 1
    faltan = []
    if not m.get("nombre"):
        faltan.append(("nombre", "¿Cómo se llama la marca o empresa?"))
    if not (m.get("paleta") or {}).get("primario"):
        faltan.append(("paleta.primario", "¿Qué color identifica a la marca (el del botón principal o del logo)?"))
    if not (m.get("tipografias") or {}).get("titulos"):
        faltan.append(("tipografias.titulos", "¿Qué tipografía usa la marca en los títulos? Si no la sabe, se usa la libre sugerida."))
    if not any((m.get("contacto") or {}).get(v) for v in VIAS_CONTACTO):
        faltan.append(("contacto", "¿Por qué vía quiere que le escriban o llamen (teléfono, WhatsApp o email)?"))
    avisos = []
    if not m.get("sector"):
        avisos.append("sector sin rellenar: pregúntale al usuario (no lo inventes).")
    if not m.get("tono"):
        avisos.append("tono sin rellenar: pregunta al usuario (cercano, serio, divertido…).")
    if not (m.get("logo") or {}).get("archivo"):
        avisos.append("no hay logo: pide el archivo al cliente.")
    pal = m.get("paleta") or {}
    if pal.get("texto") and pal.get("fondo") and contraste(pal["texto"], pal["fondo"]) < CONTRASTE_MIN:
        avisos.append(f"contraste texto/fondo {contraste(pal['texto'], pal['fondo'])}:1 < {CONTRASTE_MIN}:1.")
    if not m.get("confirmado"):
        avisos.append("el tablero aún no lo ha confirmado el usuario (confirmado: false).")
    for campo, pregunta in faltan:
        print(f"Falta {campo}: {pregunta}")
    for av in avisos:
        print(f"Aviso: {av}")
    if faltan:
        print(f"Faltan {len(faltan)} campos obligatorios.")
        return 1
    print("OK: los campos obligatorios están rellenados.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Marca desde la web del cliente: leer, proponer, mostrar y validar.")
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--cliente", required=True)
    sub = ap.add_subparsers(dest="orden", required=True)
    le = sub.add_parser("leer", parents=[comun], help="leer la home y páginas internas de la web")
    le.add_argument("--url", action="append", required=True, help="URL de la web (se puede repetir)")
    le.add_argument("--max-paginas", type=int, default=6, help="páginas internas además de la home (por defecto 6)")
    le.add_argument("--canal", choices=["kit", "chrome"], default="kit", help="navegador: kit (por defecto) o Chrome del sistema")
    pr = sub.add_parser("proponer", parents=[comun], help="crear marca/marca-inferida.json a partir de la lectura")
    pr.add_argument("--dominio", help="web a usar si se leyeron varias (p. ej. example.com)")
    pr.add_argument("--forzar", action="store_true", help="rehacer lo automático (no toca lo confirmado)")
    sub.add_parser("muestra", parents=[comun], help="tablero visual marca/tablero-marca.png")
    sub.add_parser("validar", parents=[comun], help="comprobar campos obligatorios y contraste")
    a = ap.parse_args()
    if not 0 <= getattr(a, "max_paginas", 0) <= 20:
        raise SystemExit("--max-paginas debe estar entre 0 y 20")
    r = k.Rutas(a.cliente)
    return {"leer": cmd_leer, "proponer": cmd_proponer, "muestra": cmd_muestra, "validar": cmd_validar}[a.orden](a, r)


if __name__ == "__main__":
    raise SystemExit(main())
