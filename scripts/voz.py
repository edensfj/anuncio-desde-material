"""Fase 2 · Voz con Chatterbox (local, CPU). Solo voces con permiso: la del cliente o una del banco de casa.

  python voz.py listar    --cliente DIR
  python voz.py etiquetar --marca M --voz V [--genero G] [--edad E] [--timbre T] [--energia N] [--acento A]
                          [--registros-aptos R1,R2] [--notas TEXTO] [--prueba]
  python voz.py elegir    --cliente DIR --campaña C [--voz M/V/R]
  python voz.py locutar   --cliente DIR --campaña C [--prueba-bloque N] [--con-asr]

Las voces viven en VOCES_HOME/banco/<marca>/<voz>/<registro>/ (las da de alta banco.py, de la skill clonar-voz).
Las etiquetas de cada voz van en VOCES_HOME/banco/<marca>/<voz>/etiquetas.json (no se toca perfil.json).

elegir: prioridad 1, la voz autorizada del cliente; prioridad 2, el banco de casa, por sector, tono y público
  (references/voz-por-sector.md). Si no hay ninguna voz adecuada, no genera nada: imprime cómo dar de alta una y sale con 1.
  Escribe campañas/<C>/voz/eleccion.json y el campo «voz» de marca/marca-inferida.json (salvo si la marca está confirmada).
locutar: trocea la locución de guion.json por bloques (una frase larga se parte por frases), expande cifras, teléfonos y
  siglas solo para hablar, sintetiza con locutar.py (clonar-voz) en campañas/<C>/voz/toma-NNN/ y escribe en cada bloque
  de guion.json «voz» {inicio, fin, duracion_real} con los tiempos reales de Montaje.json.
  --prueba-bloque N sintetiza solo el bloque N (1-based) y no toca guion.json.
"""
import argparse
import json
import os
import re
import subprocess
import sys

import _kit as k

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROYECTO = os.path.abspath(os.path.join(SKILL, "..", "..", ".."))
CLONAR = os.path.abspath(os.path.join(SKILL, "..", "clonar-voz", "scripts"))
TABLA_MD = os.path.join(SKILL, "references", "voz-por-sector.md")
MARCA_CASA = "casa"
SEMILLA_BASE = 341  # la misma semilla por defecto que locutar.py
LIMITE_TROZO = 295  # máximo de caracteres por bloque de Chatterbox
PAUSA_ENTRE_TROZOS_MS = 160
PAUSA_NORMAL_MS = 220
PAUSA_GANCHO_MS = 150
PAUSA_ANTES_CTA_MS = 380
ROL_PARAMS = {"gancho": {"expresion": 0.6}, "cta": {"expresion": 0.45, "ritmo": 0.98}}
SIGLAS_LEIDAS_COMO_PALABRA = {"SI", "NO", "OK", "GAS", "WIFI", "DE", "Y", "O"}
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


# --- Entorno ---------------------------------------------------------------------------------------------------------

def voces_home():
    base = os.environ.get("VOCES_HOME") or os.path.join(PROYECTO, "dependencias", "voces")
    return os.path.abspath(os.path.expanduser(base))


def python_voces():
    b = voces_home()
    for r in (os.path.join(b, "env", "bin", "python"), os.path.join(b, "env", "Scripts", "python.exe")):
        if os.path.isfile(r):
            return r
    raise SystemExit(f"No encuentro el entorno de voz en {b}/env. Define VOCES_HOME o instala la skill clonar-voz.")


def banco_dir():
    return os.path.join(voces_home(), "banco")


def entorno():
    return dict(os.environ, VOCES_HOME=voces_home(), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def norm(x):
    return k.normalizar(x or "").strip()


def buscar(palabra, texto_normalizado):
    """¿Aparece la palabra al inicio de una palabra del texto (sin tildes)?"""
    p = norm(palabra)
    return bool(p) and re.search(r"(?<!\w)" + re.escape(p), texto_normalizado) is not None


def slug_de(texto):
    s = re.sub(r"[^a-z0-9]+", "-", norm(texto)).strip("-")
    return s[:60].strip("-")


def slug_cliente(r):
    """Identificador de la marca del cliente en el banco: «slug» de marca-inferida.json o nombre de la carpeta."""
    mi = k.leer_json(os.path.join(r.marca, "marca-inferida.json")) or {}
    s = mi.get("slug") or slug_de(r.nombre_cliente)
    if not SLUG_RE.fullmatch(s or "") or len(s) > 60:
        raise SystemExit(f"Identificador de cliente no válido para el banco: «{s}». Pon «slug» en marca-inferida.json.")
    if s == MARCA_CASA:
        raise SystemExit("La carpeta del cliente no puede llamarse «casa»: ese nombre es el banco de casa.")
    return s


def comprobar_slug(texto, nombre):
    if not SLUG_RE.fullmatch(texto or "") or len(texto) > 60:
        raise SystemExit(f"{nombre} no válido: «{texto}» (minúsculas, números y guiones).")
    return texto


# --- Banco y etiquetas ------------------------------------------------------------------------------------------------

def voces_de(marca):
    """Todas las voces (cada registro) de una marca del banco, con su estado. Solo lee."""
    base = os.path.join(banco_dir(), marca)
    if not os.path.isdir(base):
        return []
    filas = []
    for voz in sorted(os.listdir(base)):
        vdir = os.path.join(base, voz)
        if not os.path.isdir(vdir):
            continue
        et = k.leer_json(os.path.join(vdir, "etiquetas.json"), {}) or {}
        suspendida = os.path.exists(os.path.join(vdir, "SUSPENDIDA"))
        for reg in sorted(os.listdir(vdir)):
            rdir = os.path.join(vdir, reg)
            if not os.path.isfile(os.path.join(rdir, "perfil.json")):
                continue
            try:
                p = k.leer_json(os.path.join(rdir, "perfil.json")) or {}
            except ValueError:
                p = {}
            if suspendida:
                estado = "suspendida"
            elif p.get("estado") != "activo":
                estado = "no activa"
            elif not str(p.get("permiso", "")).strip():
                estado = "sin permiso"
            elif not os.path.isfile(os.path.join(rdir, "referencia.wav")):
                estado = "sin referencia"
            else:
                estado = "activa"
            filas.append({"marca": marca, "voz": voz, "registro": reg, "etiquetas": et, "estado": estado,
                          "ok": estado == "activa", "prueba": bool(et.get("prueba"))})
    return filas


def apto(f):
    aptos = [norm(x) for x in (f["etiquetas"].get("registros_aptos") or [])]
    return not aptos or norm(f["registro"]) in aptos


# --- Elección por sector ----------------------------------------------------------------------------------------------

def tabla():
    with open(TABLA_MD, encoding="utf-8") as f:
        texto = f.read()
    m = re.search(r"```json\s*(.*?)```", texto, re.S)
    if not m:
        raise SystemExit("references/voz-por-sector.md no tiene el bloque JSON de la tabla.")
    return json.loads(m.group(1))


def perfil_deseado(marca_inf, brief):
    """Perfil de voz que pide el sector (y ajustes por tono y público). None si la marca no tiene sector."""
    t = tabla()
    sector = norm(marca_inf.get("sector"))
    if not sector:
        return None
    publico = norm(brief.get("publico"))
    tono = norm(marca_inf.get("tono"))
    mejor, mejor_pts = t["sectores"][-1], 0  # por defecto, la fila «defecto»
    for s in t["sectores"]:
        if not s["palabras"]:
            continue
        pts = 2 * sum(buscar(p, sector) for p in s["palabras"]) + sum(buscar(p, publico) for p in s["palabras"])
        if pts > mejor_pts:
            mejor, mejor_pts = s, pts
    d = {c: mejor.get(c) for c in ("genero", "edad", "energia", "timbre", "ritmo", "registro")}
    d["sector"] = mejor["id"]
    d["porque"] = mejor["porque"]
    d["ajustes"] = []
    for ambito, texto in (("tono", tono), ("publico", publico)):
        for claves, cambios in t["ajustes"][ambito].items():
            if any(buscar(c, texto) for c in claves.split("|")):
                d.update(cambios)
                d["ajustes"].append(f"{ambito} «{texto}»")
    return d


def puntuar(f, d):
    et = f["etiquetas"]
    pts = 0
    if d.get("genero") and norm(et.get("genero")) == norm(d["genero"]):
        pts += 4
    for campo, peso in (("energia", 2), ("timbre", 1), ("edad", 1)):
        if d.get(campo) and norm(et.get(campo)) == norm(d[campo]):
            pts += peso
    if d.get("registro") and norm(f["registro"]) == norm(d["registro"]):
        pts += 2
    return pts


def etiqueta(f):
    return f"{f['marca']}/{f['voz']}/{f['registro']}"


def parse_forzada(texto):
    partes = (texto or "").split("/")
    if len(partes) != 3 or not all(partes):
        raise SystemExit("--voz debe tener la forma MARCA/VOZ/REGISTRO.")
    return partes[0], partes[1], partes[2]


def imprimir_alta(slug, d):
    py = python_voces()
    banco_py = os.path.join(CLONAR, "banco.py")
    yo = os.path.abspath(__file__)
    perfil = ("genero " + (d.get("genero") or "cualquiera") + ", energía " + str(d.get("energia")) +
              ", timbre " + str(d.get("timbre")) + ", registro " + str(d.get("registro"))) if d else "sin perfil de sector"
    print(f"No hay ninguna voz adecuada para «{slug}» ni en el banco de casa. No he generado nada.")
    print("")
    print("Para dar de alta una voz:")
    print(f"1. Graba 10–15 s de habla natural, limpia, sin música ni ruido. Perfil que pide el sector: {perfil}.")
    print("   La voz debe ser de una persona que da su permiso (del cliente, o de casa con permiso escrito).")
    print("   Nunca uses la voz de alguien que solo aparece en un video del cliente.")
    print("2. Guarda el permiso escrito: quién autoriza, para qué uso y hasta cuándo. Es obligatorio.")
    print("3. Da de alta la voz (marca «casa» para el banco de casa, o «" + slug + "» para la del cliente):")
    print(f"   \"{py}\" \"{banco_py}\" alta --marca {MARCA_CASA} --voz VOZ --registro REGISTRO \\")
    print("       --permiso \"PERMISO ESCRITO\" --fuente \"ARCHIVO.wav\" --desde 0 --hasta 12 --origen \"DE QUIÉN\" --nota \"NOTA\"")
    print("4. Etiquétala (género, edad, timbre, energía y registros aptos):")
    print(f"   \"{sys.executable}\" \"{yo}\" etiquetar --marca {MARCA_CASA} --voz VOZ --genero hombre --edad adulta \\")
    print("       --timbre grave --energia firme --registros-aptos firme,neutro")
    print("5. Vuelve a ejecutar «elegir».")


def registrar_en_marca(r, eleccion):
    ruta = os.path.join(r.marca, "marca-inferida.json")
    mi = k.leer_json(ruta)
    if mi is None:
        print("Aviso: no hay marca/marca-inferida.json; la voz queda solo en campañas/<C>/voz/eleccion.json.")
        return
    if mi.get("confirmado") is True:
        print("Aviso: la marca está confirmada; no toco marca-inferida.json. Si cambias la voz, hazlo a mano.")
        return
    mi["voz"] = {"marca": eleccion["marca"], "voz": eleccion["voz"], "registro": eleccion["registro"]}
    k.guardar_json(ruta, mi)


def cmd_elegir(a, r):
    if not os.path.isdir(os.path.join(r.cliente, "campañas", a.campaña)):
        raise SystemExit(f"No existe la campaña «{a.campaña}» en el cliente.")
    slug = slug_cliente(r)
    mi = k.leer_json(os.path.join(r.marca, "marca-inferida.json")) or {}
    brief = k.leer_json(r.brief) or {}
    if a.voz:
        m, v, reg = parse_forzada(a.voz)
        fila = next((f for f in voces_de(m) if f["voz"] == v and f["registro"] == reg), None)
        if fila is None:
            print(f"No existe la voz {m}/{v}/{reg} en el banco.")
            return 1
        if not fila["ok"]:
            print(f"La voz {m}/{v}/{reg} no se puede usar: {fila['estado']}.")
            return 1
        eleccion = {"marca": m, "voz": v, "registro": reg, "motivo": "forzada con --voz", "alternativas": []}
    else:
        d = perfil_deseado(mi, brief)
        propias = [f for f in voces_de(slug) if f["ok"] and apto(f) and not f["prueba"]]
        if propias:
            elegida = max(propias, key=lambda f: puntuar(f, d or {}))
            motivo = f"prioridad 1: voz autorizada del cliente ({slug})."
            resto = [f for f in propias if f is not elegida]
        else:
            if d is None:
                print("La marca no tiene sector en marca/marca-inferida.json y el cliente no tiene voz propia.")
                print("Pregunta el sector al usuario y apúntalo en marca-inferida.json, o elige con --voz.")
                return 1
            casa = [f for f in voces_de(MARCA_CASA) if f["ok"] and apto(f) and not f["prueba"] and f["etiquetas"]
                    and (not d.get("genero") or norm(f["etiquetas"].get("genero")) == norm(d["genero"]))]
            if not casa:
                imprimir_alta(slug, d)
                return 1
            elegida = max(casa, key=lambda f: puntuar(f, d))
            resto = [f for f in casa if f is not elegida]
            motivo = (f"prioridad 2: banco de casa. Sector «{d['sector']}» → {d.get('genero') or 'cualquier género'}, "
                      f"energía {d.get('energia')}, timbre {d.get('timbre')}, registro {d.get('registro')}. "
                      f"{d['porque']}" + (f" Ajustes: {'; '.join(d['ajustes'])}." if d["ajustes"] else ""))
        eleccion = {"marca": elegida["marca"], "voz": elegida["voz"], "registro": elegida["registro"],
                    "motivo": motivo, "alternativas": [etiqueta(f) for f in sorted(resto, key=lambda f: -puntuar(f, d or {}))[:3]]}
    vdir = os.path.join(r.campana_dir, "voz")
    k.guardar_json(os.path.join(vdir, "eleccion.json"), eleccion)
    registrar_en_marca(r, eleccion)
    print(f"Voz elegida: {etiqueta(eleccion)}")
    print(f"Motivo: {eleccion['motivo']}")
    print(f"Alternativas: {', '.join(eleccion['alternativas']) or 'ninguna'}")
    print(f"→ {os.path.join(vdir, 'eleccion.json')}")
    return 0


def cmd_listar(a, r):
    fuentes = [("casa", MARCA_CASA)]
    if r is not None:
        fuentes.insert(0, ("cliente", slug_cliente(r)))
    for origen, marca in fuentes:
        filas = voces_de(marca)
        print(f"Voces de {origen} ({marca}): {len(filas)}")
        for f in filas:
            e = f["etiquetas"]
            etq = " · ".join(str(e[c]) for c in ("genero", "edad", "energia", "timbre") if e.get(c)) or "sin etiquetas"
            flags = " [PRUEBA]" if f["prueba"] else ""
            print(f"  {f['voz']}/{f['registro']:<10} permiso/estado: {f['estado']:<12} {etq}"
                  f" · aptos: {', '.join(e.get('registros_aptos') or []) or '—'}{flags}")
    return 0


# --- Etiquetas --------------------------------------------------------------------------------------------------------

def cmd_etiquetar(a, r):
    marca = comprobar_slug(a.marca, "Marca")
    voz = comprobar_slug(a.voz, "Voz")
    vdir = os.path.join(banco_dir(), marca, voz)
    if not any(os.path.isfile(os.path.join(vdir, reg, "perfil.json")) for reg in (os.listdir(vdir) if os.path.isdir(vdir) else [])):
        raise SystemExit(f"No existe la voz {marca}/{voz} en el banco (dala de alta con banco.py alta).")
    ruta = os.path.join(vdir, "etiquetas.json")
    et = k.leer_json(ruta, {}) or {}
    for campo, valor in (("genero", a.genero), ("edad", a.edad), ("timbre", a.timbre), ("energia", a.energia),
                         ("acento", a.acento), ("notas", a.notas)):
        if valor is not None:
            et[campo] = valor
    if a.registros_aptos is not None:
        et["registros_aptos"] = [x.strip() for x in a.registros_aptos.split(",") if x.strip()]
    et.setdefault("registros_aptos", [])
    if a.prueba:
        et["prueba"] = True
    for campo in ("genero", "edad", "timbre", "energia", "acento", "notas"):
        et.setdefault(campo, "")
    k.guardar_json(ruta, et)
    print(f"Etiquetas de {marca}/{voz} → {ruta}")
    print(f"  {et}")
    return 0


# --- Locución ---------------------------------------------------------------------------------------------------------

UNIDADES = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce",
            "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte"]
VEINTIS = ["", "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
           "veintiocho", "veintinueve"]
DECENAS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta", 7: "setenta", 8: "ochenta", 9: "noventa"}
CENTENAS = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos",
            "ochocientos", "novecientos"]
RE_TELEFONO = re.compile(r"\+?\d+(?:[ \-]\d+)+")
RE_DECIMAL = re.compile(r"(?<![\w,])(\d+),(\d+)(?!\d)")
RE_MILES = re.compile(r"\b\d{1,3}(?:\.\d{3})+\b")


def _menos_de_mil(n):
    if n < 21:
        return UNIDADES[n]
    if n < 30:
        return VEINTIS[n - 20]
    if n < 100:
        d, u = divmod(n, 10)
        return DECENAS[d] + (f" y {UNIDADES[u]}" if u else "")
    if n == 100:
        return "cien"
    c, r = divmod(n, 100)
    return CENTENAS[c] + (f" {_menos_de_mil(r)}" if r else "")


def numero_a_palabras(n):
    """Entero en español (hasta 999 millones). Por encima se deletrea."""
    if n >= 1_000_000_000:
        return " ".join(UNIDADES[int(c)] for c in str(n))
    if n == 0:
        return "cero"
    millones, resto = divmod(n, 1_000_000)
    miles, resto = divmod(resto, 1000)
    partes = []
    if millones:
        partes.append("un millón" if millones == 1 else f"{_menos_de_mil(millones)} millones")
    if miles:
        partes.append("mil" if miles == 1 else f"{_menos_de_mil(miles)} mil")
    if resto:
        partes.append(_menos_de_mil(resto))
    return " ".join(partes)


def telefono_hablado(texto):
    """Teléfono como se dicta: respeta los grupos escritos («310 555 12 34»); si viene junto, agrupa 3-3-2-2 (10 dígitos),
    3-3-3 (9) o 3-2-2 (7). Grupos de 3 dígito a dígito; de 2 como número salvo si empiezan por 0.
    «+57 3105551234» → «más cincuenta y siete, tres uno cero, cinco cinco cinco, doce, treinta y cuatro»."""
    texto = texto.strip()
    partes = [g for g in re.split(r"[\s\-.()]+", texto.lstrip("+")) if g]
    prefijo = ""
    if texto.startswith("+") and len(partes) > 1 and len(partes[0]) <= 3:
        prefijo = "más " + numero_a_palabras(int(partes[0])) + ", "
        partes = partes[1:]
    elif texto.startswith("+") and partes:
        d = partes[0]
        cc = 1 if d.startswith("1") else 2
        prefijo, partes = "más " + numero_a_palabras(int(d[:cc])) + ", ", [d[cc:]] + partes[1:]
    patrones = {10: (3, 3, 2, 2), 9: (3, 3, 3), 8: (2, 2, 2, 2), 7: (3, 2, 2)}
    agrupadas = []
    for d in partes:
        if len(d) <= 4:
            agrupadas.append(d)
            continue
        patron = patrones.get(len(d))
        if patron:
            i = 0
            for n in patron:
                agrupadas.append(d[i:i + n]); i += n
        else:
            agrupadas += [d[i:i + 3] for i in range(0, len(d), 3)]
    partes = agrupadas
    def decir(g):
        if len(g) == 2 and g[0] != "0":
            return numero_a_palabras(int(g))
        return " ".join(UNIDADES[int(c)] for c in g)
    return prefijo + ", ".join(decir(g) for g in partes)


def expandir_locucion(texto):
    """Texto para hablar: cifras, teléfonos, unidades y siglas en palabras. El texto de pantalla no se toca."""
    t = RE_MILES.sub(lambda m: m.group(0).replace(".", ""), texto)
    t = re.sub(r"(\d+)\s*€", lambda m: f"{m.group(1)} euros", t).replace("€", " euros")
    # Precios con «$» (pesos; «US$»/«USD» son dólares): «$150.000» → «150000 pesos», «$2 millones» → «2 millones de pesos».
    def _moneda(m, nombre):
        cifra, escala = m.group(1), (m.group(2) or "").strip()
        if escala.startswith("mill"):
            return f"{cifra} {escala} de {nombre}"
        return f"{cifra} {escala} {nombre}".replace("  ", " ")
    escala = r"(\s*(?:millones|millón|mil)\b)?"
    t = re.sub(r"(?:US\$|USD)\s*(\d+)" + escala, lambda m: _moneda(m, "dólares"), t)
    t = re.sub(r"\$\s*(\d+)" + escala, lambda m: _moneda(m, "pesos"), t)
    t = re.sub(r"\b24\s*/\s*7\b", "24 7", t)
    t = re.sub(r"(\d+)\s*%", lambda m: f"{m.group(1)} por ciento", t)
    t = re.sub(r"\bm[²2]\b", "metros cuadrados", t)
    t = re.sub(r"\bkm\b", "kilómetros", t)
    t = re.sub(r"\bCO2\b", "dióxido de carbono", t)
    t = re.sub(r"°\s*C\b", " grados", t)
    t = re.sub(r"\bS\.?L\.?(?!\w)", "ese ele", t)
    t = re.sub(r"\bS\.?A\.?(?!\w)", "ese a", t)
    t = re.sub(r"\bwhats\s?app\b", "guasap", t, flags=re.I)
    t = t.replace("&", " y ")
    t = RE_TELEFONO.sub(lambda m: telefono_hablado(m.group(0))
                        if len(re.sub(r"\D", "", m.group(0))) >= 6 else m.group(0), t)
    t = RE_DECIMAL.sub(lambda m: f"{numero_a_palabras(int(m.group(1)))} coma {numero_a_palabras(int(m.group(2)))}", t)
    t = re.sub(r"\b\d+\b", lambda m: numero_a_palabras(int(m.group(0))), t)
    t = re.sub(r"\b[A-ZÁÉÍÓÚÑ]{2,5}\b",
               lambda m: m.group(0) if m.group(0) in SIGLAS_LEIDAS_COMO_PALABRA else " ".join(m.group(0)), t)
    t = re.sub(r"\b(veinti)?uno (millón|millones de|mil)\b", lambda m: (m.group(1) or "") + ("ún " if m.group(1) else "un ") + m.group(2), t)
    return re.sub(r"\s+", " ", t).strip()


def _partir(frase, maximo):
    """Frase demasiado larga: se parte por palabras sin pasar del máximo."""
    if len(frase) <= maximo:
        return [frase]
    out, actual = [], ""
    for palabra in frase.split():
        if actual and len(actual) + 1 + len(palabra) > maximo:
            out.append(actual)
            actual = palabra
        else:
            actual = f"{actual} {palabra}".strip()
    if actual:
        out.append(actual)
    return out


def trocear(texto, maximo=LIMITE_TROZO):
    """Parte por frases y agrupa frases mientras quepan en el máximo de Chatterbox."""
    piezas = []
    for frase in (f for f in re.split(r"(?<=[.!?…])\s+", texto.strip()) if f):
        piezas.extend(_partir(frase, maximo))
    trozos, actual = [], ""
    for p in piezas:
        if actual and len(actual) + 1 + len(p) > maximo:
            trozos.append(actual)
            actual = p
        else:
            actual = f"{actual} {p}".strip()
    if actual:
        trozos.append(actual)
    return trozos


def aplicar_pronunciacion(texto, pron):
    """Sustituye palabras por su forma hablada («MiMarcaPro» → «Mi Marca Pro»), solo para la voz; la pantalla no cambia."""
    for escrito, hablado in (pron or {}).items():
        texto = re.sub(r"(?<!\w)" + re.escape(escrito) + r"(?!\w)", hablado, texto, flags=re.I)
    return texto


def construir_piezas(g, pronunciacion=None, ajustes=None):
    """Una pieza por trozo de locución (para locutar.py). Devuelve también el bloque de guion de cada una.
    pronunciacion: {escrito: hablado} (de marca-inferida.json). ajustes: expresion/guia/temperatura que sustituyen
    a los de cada rol en todos los bloques."""
    bloques = g.get("bloques") or []
    piezas = []
    for i, b in enumerate(bloques):
        loc = (b.get("locucion") or "").strip()
        if not loc:
            continue
        trozos = trocear(expandir_locucion(aplicar_pronunciacion(loc, pronunciacion)))
        siguiente = bloques[i + 1] if i + 1 < len(bloques) else {}
        for j, trozo in enumerate(trozos):
            if j < len(trozos) - 1:
                pausa = PAUSA_ENTRE_TROZOS_MS
            elif siguiente.get("rol") == "cta" and (siguiente.get("locucion") or "").strip():
                pausa = PAUSA_ANTES_CTA_MS
            elif b.get("rol") == "gancho":
                pausa = PAUSA_GANCHO_MS
            else:
                pausa = PAUSA_NORMAL_MS
            item = {"texto": trozo, "pausa_ms": pausa, **ROL_PARAMS.get(b.get("rol"), {}), **(ajustes or {})}
            piezas.append({"indice": i, "bloque": b.get("id"), "rol": b.get("rol"), "parte": j + 1, "de": len(trozos),
                           "locucion": loc, "hablado": trozo, "item": item})
    for n, p in enumerate(piezas):
        p["item"]["semilla"] = SEMILLA_BASE + n
    return piezas


def siguiente_toma(vdir):
    nums = []
    for nombre in (os.listdir(vdir) if os.path.isdir(vdir) else []):
        m = re.fullmatch(r"toma-(\d+)", nombre)
        if m:
            nums.append(int(m.group(1)))
    return f"toma-{(max(nums) + 1 if nums else 1):03d}"


def transcribir(salida):
    kit = k.python_kit()
    if not kit:
        raise SystemExit("Falta el Python del kit de edición (REELS_CODEX_KIT) para la transcripción.")
    modelo = k.modelo_whisper("turbo")
    cmd = [kit, os.path.join(CLONAR, "transcribir.py"), os.path.join(salida, "Locucion.wav"),
           "--guion", os.path.join(salida, "Guion.txt"), "--salida", salida, "--modelo", modelo]
    return subprocess.run([str(c) for c in cmd], env=entorno()).returncode


def sintetizar(r, eleccion, piezas, con_asr):
    vdir = os.path.join(r.campana_dir, "voz")
    os.makedirs(vdir, exist_ok=True)
    salida = os.path.join(vdir, siguiente_toma(vdir))
    doc = {"bloques": [p["item"] for p in piezas], "lufs": -18, "motor": "chatterbox"}
    ruta_doc = os.path.join(vdir, "guion-voz.json")
    k.guardar_json(ruta_doc, doc)
    print(f"Sintetizando {len(piezas)} trozos con {etiqueta(eleccion)} → {salida}", flush=True)
    cmd = [python_voces(), os.path.join(CLONAR, "locutar.py"), "--marca", eleccion["marca"],
           "--voz", eleccion["voz"], "--registro", eleccion["registro"], "--guion", ruta_doc,
           "--salida", salida, "--motor", "chatterbox"]
    # No se pasa --con-asr a locutar.py: lanza Whisper sin --modelo y busca ~/.reels-codex. Lo hace transcribir() con el kit.
    rc = subprocess.run([str(c) for c in cmd], env=entorno()).returncode
    if rc:
        print(f"locutar.py terminó con error (código {rc}). Toma parcial en {salida}; guion.json no se ha tocado.")
        return None, None
    k.guardar_json(os.path.join(salida, "guion-voz.json"), doc)
    k.guardar_json(os.path.join(salida, "mapa.json"), [
        {"trozo": n + 1, "bloque": p["bloque"], "rol": p["rol"], "parte": f"{p['parte']}/{p['de']}",
         "texto_guion": p["locucion"], "texto_hablado": p["hablado"]} for n, p in enumerate(piezas)])
    if con_asr:
        rc = transcribir(salida)
        if rc:
            print(f"Aviso: la transcripción terminó con error (código {rc}); el WAV sí está generado.")
    montaje = k.leer_json(os.path.join(salida, "Montaje.json"))
    if montaje is None:
        raise SystemExit(f"No se encontró Montaje.json en {salida}.")
    return salida, montaje


def rangos_por_bloque(piezas, montaje):
    bl = montaje["bloques"]
    if len(bl) != len(piezas):
        raise SystemExit(f"Montaje.json tiene {len(bl)} bloques y se enviaron {len(piezas)}; no actualizo guion.json.")
    rango = {}
    for p, m in zip(piezas, bl):
        ini, fin = rango.get(p["indice"], (m["inicio"], m["fin"]))
        rango[p["indice"]] = (min(ini, m["inicio"]), max(fin, m["fin"]))
    return rango


def cmd_locutar(a, r):
    eleccion = k.leer_json(os.path.join(r.campana_dir, "voz", "eleccion.json"))
    if eleccion is None:
        raise SystemExit("No hay voz elegida. Ejecuta antes: voz.py elegir --cliente ... --campaña ...")
    ruta_guion = os.path.join(r.campana_dir, "guion.json")
    g = k.leer_json(ruta_guion)
    if g is None:
        raise SystemExit(f"No existe {ruta_guion}.")
    marca = k.leer_json(os.path.join(r.cliente, "marca", "marca-inferida.json")) or {}
    ajustes = {c: v for c in ("expresion", "guia", "temperatura") if (v := getattr(a, c, None)) is not None}
    piezas = construir_piezas(g, marca.get("pronunciacion"), ajustes)
    if ajustes:
        print("Ajustes de voz para todos los bloques: " + ", ".join(f"{c} {v}" for c, v in ajustes.items()))
    if not piezas:
        raise SystemExit("El guion no tiene locución en ningún bloque.")
    if a.prueba_bloque is not None:
        n = a.prueba_bloque - 1
        if not 0 <= n < len(g["bloques"]):
            raise SystemExit(f"El guion tiene {len(g['bloques'])} bloques; --prueba-bloque debe estar entre 1 y ese número.")
        piezas = [p for p in piezas if p["indice"] == n]
        if not piezas:
            raise SystemExit(f"El bloque {a.prueba_bloque} no tiene locución.")
        print(f"Prueba del bloque {a.prueba_bloque} ({g['bloques'][n]['id']}, {g['bloques'][n]['rol']}): "
              f"{len(piezas)} trozo(s). guion.json no se modifica.")
    salida, montaje = sintetizar(r, eleccion, piezas, a.con_asr)
    if salida is None:
        return 1
    print(f"Guardado {os.path.join(salida, 'Locucion.wav')} · {montaje['medidas']['duracion_s']} s")
    if a.prueba_bloque is not None:
        return 0
    rango = rangos_por_bloque(piezas, montaje)
    for i, b in enumerate(g["bloques"]):
        if i in rango:
            ini, fin = rango[i]
            b["voz"] = {"inicio": round(ini, 3), "fin": round(fin, 3), "duracion_real": round(fin - ini, 3)}
        else:
            b["voz"] = {"inicio": None, "fin": None, "duracion_real": 0.0}
    k.guardar_json(ruta_guion, g)
    print("")
    print(f"{'bloque':<7}{'rol':<15}{'objetivo s':>11}{'real s':>9}{'dif. s':>9}")
    tot_obj = 0.0
    for i, b in enumerate(g["bloques"]):
        obj = float(b.get("duracion_objetivo") or 0)
        tot_obj += obj
        if i in rango:
            real = rango[i][1] - rango[i][0]
            print(f"{b['id']:<7}{b['rol']:<15}{obj:>11.1f}{real:>9.2f}{real - obj:>+9.2f}")
        else:
            print(f"{b['id']:<7}{b['rol']:<15}{obj:>11.1f}{'—':>9}{'—':>9}")
    total_wav = montaje["medidas"]["duracion_s"]
    print(f"Total: objetivo {tot_obj:.1f} s · locución real {total_wav:.2f} s (WAV, con colas) · "
          f"dif. {total_wav - tot_obj:+.2f} s")
    print(f"guion.json actualizado con tiempos reales. Salida: {salida}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--cliente", required=True)
    sub = ap.add_subparsers(dest="orden", required=True)
    li = sub.add_parser("listar", help="voces del cliente (si se da --cliente) y de casa, con etiquetas y permiso")
    li.add_argument("--cliente")
    e = sub.add_parser("etiquetar", help="escribe banco/<marca>/<voz>/etiquetas.json")
    e.add_argument("--marca", required=True)
    e.add_argument("--voz", required=True)
    for campo in ("genero", "edad", "timbre", "energia", "acento", "notas"):
        e.add_argument("--" + campo)
    e.add_argument("--registros-aptos", dest="registros_aptos", help="lista separada por comas")
    e.add_argument("--prueba", action="store_true", help="marca la voz como de prueba (no se elige sola)")
    el = sub.add_parser("elegir", parents=[comun], help="elige la voz según prioridad, sector y etiquetas")
    el.add_argument("--campaña", required=True)
    el.add_argument("--voz", help="fuerza MARCA/VOZ/REGISTRO (debe existir y tener permiso)")
    lo = sub.add_parser("locutar", parents=[comun], help="sintetiza la locución de guion.json")
    lo.add_argument("--campaña", required=True)
    lo.add_argument("--prueba-bloque", type=int, dest="prueba_bloque", help="sintetiza solo el bloque N (1-based)")
    lo.add_argument("--con-asr", action="store_true", help="transcribe el WAV para cotejarlo con el guion")
    lo.add_argument("--expresion", type=float, help="Chatterbox, 0.25–1.2 (más alto = más emoción; por defecto según el rol)")
    lo.add_argument("--guia", type=float, help="Chatterbox, 0.1–1.2 (más bajo = más libre y expresivo)")
    lo.add_argument("--temperatura", type=float, help="Chatterbox, 0.3–1.15")
    a = ap.parse_args()
    if a.orden == "etiquetar":
        return cmd_etiquetar(a, None)
    if a.orden == "listar":
        r = k.Rutas(a.cliente) if a.cliente else None
    else:
        r = k.Rutas(a.cliente, a.campaña)
    return {"listar": cmd_listar, "elegir": cmd_elegir, "locutar": cmd_locutar}[a.orden](a, r)


if __name__ == "__main__":
    raise SystemExit(main())
