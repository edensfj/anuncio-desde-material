"""Fase 2 · Guion (locución y cartelas; la voz va en otro paso).

  python guion.py plantilla     --cliente C --campaña N --estructura anuncio-15|anuncio-30|anuncio-60|reel [--forzar]
  python guion.py sugerir-clips --cliente C --campaña N [--por-bloque 5]
  python guion.py validar       --cliente C --campaña N
  python guion.py texto         --cliente C --campaña N

plantilla: crea campañas/<campaña>/guion.json con los bloques de la estructura, con la duración, los formatos y el CTA
  del brief. Claude escribe después «locucion» y «texto_pantalla» de cada bloque. No pisa un guion existente salvo --forzar.
sugerir-clips: para cada bloque busca en el banco los segmentos que encajan (la misma búsqueda que «catalogar.py buscar»)
  y los guarda en «clips_sugeridos». No toca «clips», que elige Claude.
validar: duración de la locución por bloque y total, cartelas, gancho y CTA, clips elegidos y reglas del brief.
  Sale con código 1 si hay errores.
texto: guion.md legible y locucion.txt (solo la locución, un bloque por línea) para la fase de voz.
"""
import _arranque  # noqa: F401  (usa el Python del kit)
import argparse
import datetime
import os
import re

import _kit as k
import catalogar

ESTRUCTURAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "estructuras-guion.json")
ORIENTACION_FORMATO = {"9:16": "vertical", "4:5": "vertical", "1:1": "cuadrado", "16:9": "horizontal"}
ROLES_CON_VOZ = ("gancho", "problema", "solucion", "oferta", "cta")


def cargar_estructuras():
    return k.leer_json(ESTRUCTURAS)


def ruta_guion(r):
    return os.path.join(r.campana_dir, "guion.json")


def cargar_guion(r):
    g = k.leer_json(ruta_guion(r))
    if g is None:
        raise SystemExit(f"No existe {ruta_guion(r)}. Crea la plantilla con: guion.py plantilla --estructura ...")
    return g


def palabras(texto):
    return len(re.findall(r"\S+", texto or ""))


def solo_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def mencion(termino, texto):
    """¿Aparece el término en el texto? Sin tildes, por palabras completas."""
    t = k.normalizar(termino).strip()
    return bool(t) and re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", k.normalizar(texto)) is not None


def signos_desequilibrados(texto):
    """¿…? y ¡…!: cada apertura tiene su cierre y cada cierre su apertura, leyendo el texto de corrido."""
    problemas = []
    for abre, cierra in (("¿", "?"), ("¡", "!")):
        pila = 0
        for ch in texto:
            if ch == abre:
                pila += 1
            elif ch == cierra:
                if pila:
                    pila -= 1
                else:
                    problemas.append(f"«{cierra}» sin «{abre}» de apertura")
        if pila:
            problemas.append(f"«{abre}» sin «{cierra}» de cierre")
    return problemas


def texto_bloque(b):
    return " ".join([b.get("locucion") or ""] + list(b.get("texto_pantalla") or [])).strip()


# --- plantilla -----------------------------------------------------------------------------------------------------

def cmd_plantilla(a, r):
    brief = k.leer_json(r.brief)
    if brief is None:
        print(f"Falta {r.brief}. Haz antes el brief con brief.py (plantilla y validar).")
        return 1
    if os.path.isfile(ruta_guion(r)) and not a.forzar:
        print(f"Ya existe {ruta_guion(r)}; no lo toco. Usa --forzar para crear una plantilla nueva.")
        return 0
    est = cargar_estructuras()
    base = est["estructuras"].get(a.estructura)
    if base is None:
        print(f"Estructura no válida: «{a.estructura}». Usa: {', '.join(est['estructuras'])}")
        return 1
    wps = est["parametros"]["palabras_por_segundo"]
    suma = sum(b["duracion_s"] for b in base["bloques"])
    dur_brief = brief.get("duracion_s")
    objetivo = dur_brief if isinstance(dur_brief, (int, float)) and dur_brief > 0 else base["duracion_s"]
    factor = objetivo / suma
    avisos = []
    if abs(objetivo - base["duracion_s"]) / base["duracion_s"] > 0.3:
        avisos.append(f"el brief pide {objetivo} s y la estructura {a.estructura} tiene {base['duracion_s']} s; "
                      "los bloques se han escalado. Revisa si conviene otra estructura.")
    if not brief.get("formatos"):
        avisos.append("el brief no tiene formatos; completa «formatos» antes de montar.")
    bloques = []
    for i, b in enumerate(base["bloques"], 1):
        info = est["roles"][b["rol"]]
        dur = round(b["duracion_s"] * factor * 2) / 2  # pasos de medio segundo
        bloques.append({"id": f"b{i:02d}", "rol": b["rol"], "duracion_objetivo": dur,
                        "palabras_max": round(dur * wps), "visual": info["visual"], "pista": info["pista"],
                        "locucion": "", "texto_pantalla": [], "clips": [], "clips_sugeridos": [], "notas": ""})
    guion = {"version": 1, "estructura": a.estructura, "duracion_objetivo": objetivo,
             "formatos": brief.get("formatos") or [], "cta": brief.get("cta") or {}, "bloques": bloques,
             "creado": datetime.date.today().isoformat()}
    k.guardar_json(ruta_guion(r), guion)
    print(f"Plantilla creada: {ruta_guion(r)} ({len(bloques)} bloques, {objetivo} s)")
    for b in bloques:
        print(f"  {b['id']}  {b['rol']:<14} {b['duracion_objetivo']:>5} s  máx. {b['palabras_max']} palabras  visual: {b['visual']}")
    for av in avisos:
        print(f"Aviso: {av}")
    print("Siguiente: escribe «locucion» y «texto_pantalla» de cada bloque; luego sugerir-clips.")
    return 0


# --- sugerir-clips -------------------------------------------------------------------------------------------------

def candidato(s, puntuacion, penalizado, orientacion_ok, bloque):
    return {"id": s["id"], "puntuacion": round(puntuacion, 2), "descripcion": s.get("descripcion"),
            "archivo": s.get("archivo"), "inicio": s.get("inicio"), "fin": s.get("fin"), "duracion": s.get("duracion"),
            "orientacion": s.get("orientacion"), "miniatura": s.get("miniatura"), "penalizado": penalizado,
            "orientacion_ok": orientacion_ok,
            "cubre_bloque": (s.get("duracion") or 0) >= (bloque.get("duracion_objetivo") or 0)}


def cmd_sugerir(a, r):
    g = cargar_guion(r)
    brief = k.leer_json(r.brief) or {}
    cat = k.leer_json(r.catalogo_json)
    if not cat or not cat.get("segmentos"):
        print("El banco está vacío. Describe y fusiona el material antes (catalogar.py fusionar).")
        return 1
    usables = [s for s in cat["segmentos"] if s.get("usable") is not False]
    if not usables:
        print("Ningún segmento del banco está marcado como usable. Revisa «usable» en el catálogo (o describe más clips).")
        return 1
    orientacion = ORIENTACION_FORMATO.get((g.get("formatos") or [None])[0])
    for b in g["bloques"]:
        consulta = " ".join(x for x in [b.get("locucion") or ""] + list(b.get("texto_pantalla") or []) if x).strip()
        if not consulta:
            consulta = f"{brief.get('producto_servicio') or ''} {brief.get('mensaje_clave') or ''}".strip()
            print(f"{b['id']} ({b['rol']}): sin texto; busco con el producto del brief.")
        if not catalogar.tokens_consulta(consulta):
            b["clips_sugeridos"] = []
            print(f"{b['id']} ({b['rol']}): sin palabras útiles para buscar; escribe la locución primero.")
            continue
        cand = [candidato(s, pt, pen, True, b) for pt, s, pen in catalogar.buscar_en_catalogo(usables, consulta, orientacion)]
        if len(cand) < a.por_bloque and orientacion:
            ids = {c["id"] for c in cand}
            for pt, s, pen in catalogar.buscar_en_catalogo(usables, consulta):
                if s["id"] not in ids and len(cand) < a.por_bloque:
                    cand.append(candidato(s, pt, pen, False, b))
                    ids.add(s["id"])
            if any(not c["orientacion_ok"] for c in cand):
                print(f"Aviso: {b['id']} ({b['rol']}): no hay suficientes clips en {orientacion}; "
                      "algunos son de otra orientación (orientacion_ok: false).")
        b["clips_sugeridos"] = cand[:a.por_bloque]
        n = len(b["clips_sugeridos"])
        print(f"{b['id']} ({b['rol']}): {n} {'candidato' if n == 1 else 'candidatos'}" +
              (f" → mejor: {b['clips_sugeridos'][0]['id']}" if b["clips_sugeridos"] else ""))
    k.guardar_json(ruta_guion(r), g)
    print(f"→ {ruta_guion(r)}")
    return 0


# --- validar -------------------------------------------------------------------------------------------------------

def cmd_validar(a, r):
    est = cargar_estructuras()
    par = est["parametros"]
    tol = par["tolerancia_duracion"]
    g = cargar_guion(r)
    brief = k.leer_json(r.brief) or {}
    marca = k.leer_json(os.path.join(r.marca, "marca-inferida.json")) or {}
    cat = k.leer_json(r.catalogo_json) or {"segmentos": []}
    por_id = {s["id"]: s for s in cat.get("segmentos", [])}
    errores, avisos = [], []
    bloques = g.get("bloques") or []
    roles = [b["rol"] for b in bloques]

    for rol in ("gancho", "cta"):
        if rol not in roles:
            errores.append(f"falta el bloque «{rol}»")
    if bloques and bloques[0]["rol"] != "gancho":
        avisos.append("el primer bloque no es el gancho.")

    tol_loc = par.get("tolerancia_locucion", 0.15)
    total_dur = 0.0  # duración de la pieza: cada bloque cuenta su tiempo real o su objetivo, lo que sea mayor
    usados_reales = 0
    tabla = []
    for b in bloques:
        bid, rol = b["id"], b["rol"]
        dur = b.get("duracion_objetivo") or 0
        texto = (b.get("locucion") or "").strip()
        voz = b.get("voz") or {}
        real = voz.get("duracion_real")
        if texto and isinstance(real, (int, float)) and real > 0:
            est_s, origen = float(real), "real"
            usados_reales += 1
        else:
            est_s, origen = palabras(texto) / par["palabras_por_segundo"], "estimada"
        if not texto:
            dur_bloque, loc_txt = dur, "sin locución"
        elif b.get("visual") == "voz":
            dur_bloque, loc_txt = est_s, f"{est_s:.1f} s ({origen})"
        else:
            dur_bloque, loc_txt = max(est_s, dur), f"{est_s:.1f} s ({origen})"
        total_dur += dur_bloque
        tabla.append(f"  {bid}  {rol:<14} objetivo {dur:>5} s · locución {loc_txt} · bloque {dur_bloque:5.1f} s")
        if texto and est_s > dur * (1 + tol_loc):
            errores.append(f"{bid} ({rol}): la locución dura {est_s:.1f} s ({origen}) y el bloque {dur} s; "
                           f"no puede pasar de +{tol_loc:.0%}. Máximo {b.get('palabras_max')} palabras.")
        if not texto and rol in ROLES_CON_VOZ:
            avisos.append(f"{bid} ({rol}) no tiene locución.")
        concatenado = " ".join(str(c) for c in b.get("texto_pantalla") or [])
        for problema in signos_desequilibrados(concatenado):
            avisos.append(f"{bid}: texto de pantalla con {problema} («{concatenado}»).")
        for c in b.get("texto_pantalla") or []:
            n = palabras(c)
            if n > par["cartela_palabras_error"]:
                errores.append(f"{bid}: cartela de {n} palabras («{c}»); máximo {par['cartela_palabras_error']}.")
            elif n > par["cartela_palabras_aviso"]:
                avisos.append(f"{bid}: cartela de {n} palabras («{c}»); lo recomendado son {par['cartela_palabras_aviso']}.")

        elegidos = []
        for cid in b.get("clips") or []:
            s = por_id.get(cid)
            if s is None:
                errores.append(f"{bid}: el clip «{cid}» no existe en el banco.")
                continue
            if s.get("usable") is False:
                errores.append(f"{bid}: el clip {cid} está marcado como no usable ({s.get('motivo_no_usable') or 'sin motivo'}).")
            elegidos.append(s)
        if b.get("visual") == "clip" and not elegidos:
            avisos.append(f"{bid} ({rol}) es de clips y no tiene ninguno elegido; usa sugerir-clips y elige.")
        dur_clips = sum(s.get("duracion") or 0 for s in elegidos)
        if elegidos and dur_clips < dur - 0.01:
            errores.append(f"{bid}: los clips suman {dur_clips:.1f} s y el bloque dura {dur} s.")
        for termino in brief.get("no_debe_aparecer") or []:
            if mencion(termino, texto_bloque(b)):
                errores.append(f"{bid}: el texto menciona «{termino}», que el brief pide no mostrar.")
            for s in elegidos:
                visto = " ".join([s.get("descripcion") or "", " ".join(s.get("objetos") or []),
                                  " ".join(s.get("acciones") or []), " ".join(s.get("es") or [])])
                if mencion(termino, visto):
                    errores.append(f"{bid}: el clip {s['id']} muestra «{termino}», que el brief pide no mostrar.")

    objetivo = g.get("duracion_objetivo") or 0
    if objetivo and abs(total_dur - objetivo) > objetivo * tol:
        errores.append(f"la pieza suma {total_dur:.1f} s por bloques y el objetivo es {objetivo} s (±{tol:.0%}).")

    todo_texto = " ".join(texto_bloque(b) for b in bloques)
    for termino in brief.get("debe_aparecer") or []:
        if not mencion(termino, todo_texto):
            avisos.append(f"«{termino}» (debe aparecer) no aparece en ningún texto del guion.")
    if brief.get("oferta") and "oferta" not in roles:
        avisos.append("el brief tiene oferta y el guion no tiene bloque «oferta».")
    if not (g.get("formatos") or []):
        avisos.append("el guion no tiene formatos.")

    # CTA frente a los datos de contacto del brief (y, si faltan, de la marca)
    cta_txt = " ".join(texto_bloque(b) for b in bloques if b["rol"] == "cta")
    cb = brief.get("cta") or {}
    cm = marca.get("contacto") or {}
    for campo in ("telefono", "whatsapp"):
        dato_b, dato_m = cb.get(campo), cm.get(campo)
        if dato_b and dato_m and solo_digitos(dato_b)[-7:] != solo_digitos(dato_m)[-7:]:
            errores.append(f"el {campo} del brief ({dato_b}) no coincide con el de la marca ({dato_m}).")
        dato = dato_b or dato_m
        if dato and solo_digitos(dato)[-7:] and solo_digitos(dato)[-7:] not in solo_digitos(cta_txt):
            errores.append(f"el CTA no lleva el {campo} ({dato}).")
    if cb.get("web") and re.sub(r"^(https?://)?(www\.)?", "", cb["web"]).strip("/").lower() not in cta_txt.lower():
        errores.append(f"el CTA no lleva la web del brief ({cb['web']}).")
    if not any(cb.get(c) or cm.get(c) for c in ("telefono", "whatsapp", "web")):
        avisos.append("el CTA no tiene teléfono, WhatsApp ni web en el brief ni en la marca.")

    print("Bloques:")
    print("\n".join(tabla))
    print(f"Duración de la pieza: {total_dur:.1f} s · objetivo {objetivo} s")
    if usados_reales:
        print(f"Usando los tiempos reales de la voz (voz.duracion_real) en {usados_reales} bloques.")
    for e in errores:
        print(f"Error: {e}")
    for av in avisos:
        print(f"Aviso: {av}")
    if errores:
        print(f"{len(errores)} errores y {len(avisos)} avisos.")
        return 1
    print(f"OK: sin errores ({len(avisos)} avisos).")
    return 0


# --- texto ---------------------------------------------------------------------------------------------------------

def celda(t):
    return str(t or "").replace("|", "\\|").replace("\n", " ").strip() or "—"


def cmd_texto(a, r):
    est = cargar_estructuras()
    wps = est["parametros"]["palabras_por_segundo"]
    g = cargar_guion(r)
    cat = k.leer_json(r.catalogo_json) or {"segmentos": []}
    por_id = {s["id"]: s for s in cat.get("segmentos", [])}
    cta = g.get("cta") or {}
    cta_txt = " · ".join(f"{x}: {cta[x]}" for x in ("texto", "telefono", "whatsapp", "web", "direccion") if cta.get(x))
    L = [f"# Guion · {r.nombre_cliente} · campaña «{r.campana}»", "",
         f"Estructura: {g['estructura']} · duración objetivo: {g['duracion_objetivo']} s · "
         f"formatos: {', '.join(g.get('formatos') or []) or '—'}", ""]
    if cta_txt:
        L += [f"CTA del brief: {cta_txt}", ""]
    L += ["| Tiempo | Bloque | Locución | Cartelas | Clips elegidos |", "|---|---|---|---|---|"]
    t0, locuciones, total_palabras = 0.0, [], 0
    for b in g["bloques"]:
        t1 = t0 + (b.get("duracion_objetivo") or 0)
        clips = ", ".join(f"{cid} ({(por_id.get(cid) or {}).get('duracion') or 0:.1f} s)" for cid in b.get("clips") or [])
        loc = (b.get("locucion") or "").strip()
        total_palabras += palabras(loc)
        L.append(f"| {t0:.1f}–{t1:.1f} s | {celda(b['rol'])} ({b['id']}) | {celda(loc)} | "
                 f"{celda('; '.join(b.get('texto_pantalla') or []))} | {celda(clips)} |")
        if loc:
            locuciones.append(" ".join(loc.split()))
        t0 = t1
    L += ["", f"Locución: {total_palabras} palabras (~{total_palabras / wps:.1f} s a {wps} palabras por segundo).", "",
          "Los bloques «motion» y «imagen» se montan con las cartelas; los de «clip» usan los clips de la columna final.", ""]
    ruta_md = os.path.join(r.campana_dir, "guion.md")
    ruta_loc = os.path.join(r.campana_dir, "locucion.txt")
    with open(ruta_md, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    with open(ruta_loc, "w", encoding="utf-8") as f:
        f.write("\n".join(locuciones) + ("\n" if locuciones else ""))
    print(f"→ {ruta_md}\n→ {ruta_loc} ({len(locuciones)} bloques con locución)")
    print("Recuerda: ejecuta validar antes de dar el guion por bueno.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Guion de la campaña: plantilla, clips sugeridos, validación y texto.")
    comun = argparse.ArgumentParser(add_help=False)
    comun.add_argument("--cliente", required=True)
    comun.add_argument("--campaña", required=True)
    sub = ap.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("plantilla", parents=[comun], help="crear guion.json con los bloques de una estructura")
    p.add_argument("--estructura", required=True, choices=["anuncio-15", "anuncio-30", "anuncio-60", "reel"])
    p.add_argument("--forzar", action="store_true", help="sobrescribir un guion.json existente")
    s = sub.add_parser("sugerir-clips", parents=[comun], help="buscar clips del banco para cada bloque")
    s.add_argument("--por-bloque", type=int, default=5, help="candidatos por bloque (por defecto 5)")
    sub.add_parser("validar", parents=[comun], help="comprobar duraciones, cartelas, CTA y clips")
    sub.add_parser("texto", parents=[comun], help="exportar guion.md y locucion.txt")
    a = ap.parse_args()
    if a.orden == "sugerir-clips" and a.por_bloque < 1:
        raise SystemExit("--por-bloque debe ser al menos 1")
    r = k.Rutas(a.cliente, a.campaña)
    return {"plantilla": cmd_plantilla, "sugerir-clips": cmd_sugerir, "validar": cmd_validar,
            "texto": cmd_texto}[a.orden](a, r)


if __name__ == "__main__":
    raise SystemExit(main())
