#!/usr/bin/env node
'use strict'
// Lee la web de un cliente con Playwright: la home y hasta N páginas internas del mismo dominio.
// Guarda en <cliente>/marca/web/<dominio>/ las capturas (escritorio 1440 y móvil 390), paginas.json (datos crudos) y
// texto.md (para que Claude lo lea). Descarga los logos a <cliente>/marca/logos/. Lo llama marca.py leer.
// No rellena formularios, no hace login y no sigue enlaces de otros dominios.
//
//   node marca_web.cjs --cliente DIR --url URL [--url URL ...] [--max-paginas 6] [--canal kit|chrome]

const crypto = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const {lanzar} = require('./navegador.cjs')

const ESCRITORIO = {width: 1440, height: 900}
const MOVIL = {width: 390, height: 844}
const ALTO_MAX = 4000
const TEXTO_MAX = 8000
const LOGO_MAX_BYTES = 2 * 1024 * 1024
const LOGOS_MAX = 12
const EXT = {
  'image/svg+xml': 'svg', 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif',
  'image/x-icon': 'ico', 'image/vnd.microsoft.icon': 'ico', 'image/avif': 'avif',
}
const EXCLUIR = /\.(pdf|jpe?g|png|gif|webp|svg|ico|zip|rar|mp4|mov|mp3|wav|docx?|xlsx?|pptx?)$|wp-admin|wp-login|login|logout|carrito|cart|checkout|mi-cuenta|account|\/feed\/?$/i
// Prioridad de enlaces: servicios/productos, nosotros, contacto, portafolio, y temas de oficio (precio, oferta…).
const PRIORIDAD = [
  [/servicio|service|producto|product|tienda|shop/, 10],
  [/nosotros|quienes|about|empresa|sobre/, 8],
  [/contacto|contact/, 8],
  [/portafolio|portfolio|proyecto|project|trabajo|galeria|casos|clientes/, 7],
  [/precio|oferta|promocion|reparacion|instalacion|mantenimiento/, 5],
]

const sinAcentos = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
const recorta = (s, n) => {
  const t = String(s || '').replace(/\s+/g, ' ').trim()
  return t.length > n ? t.slice(0, n) + '…' : t
}
const relCliente = (cliente, f) => path.relative(cliente, f).split(path.sep).join('/')
const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'x'
const normaUrl = (u) => {
  const x = new URL(u)
  x.hash = ''
  x.search = ''
  if (x.pathname.length > 1) x.pathname = x.pathname.replace(/\/+$/, '')
  return x.href
}

function argumentos(argv) {
  const o = {cliente: null, urls: [], maxPaginas: 6, canal: 'kit'}
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    const valor = () => {
      if (i + 1 >= argv.length) throw new Error(`Falta valor para ${a}`)
      return argv[++i]
    }
    if (a === '--cliente') o.cliente = path.resolve(valor())
    else if (a === '--url') o.urls.push(valor())
    else if (a === '--max-paginas') o.maxPaginas = Number(valor())
    else if (a === '--canal') o.canal = valor()
    else throw new Error(`Opción desconocida: ${a}`)
  }
  if (!o.cliente) throw new Error('Falta --cliente')
  if (!o.urls.length) throw new Error('Falta --url')
  if (!Number.isInteger(o.maxPaginas) || o.maxPaginas < 0 || o.maxPaginas > 20)
    throw new Error('--max-paginas debe ser un entero entre 0 y 20')
  for (const u of o.urls) {
    const x = new URL(u)
    if (!/^https?:$/.test(x.protocol)) throw new Error(`URL no válida (solo http o https): ${u}`)
  }
  return o
}

// Cierra un banner de cookies solo si el botón es de «rechazar» (o similar) y está dentro de un banner reconocible.
async function cerrarCookies(pag) {
  const clic = await pag.evaluate(() => {
    const re = /^(rechazar( todas?| todo| las cookies)?|reject( all)?|decline( all)?|solo necesarias|only necessary|no, gracias)$/i
    const banner = (el) => el.closest('[id*="cookie" i],[class*="cookie" i],[id*="consent" i],[class*="consent" i],' +
      '[id*="gdpr" i],[class*="gdpr" i],[id*="onetrust" i],[id*="cookiebot" i],[role="dialog"],[aria-modal="true"]')
    for (const el of document.querySelectorAll('button,a,[role="button"],input[type="button"],input[type="submit"]')) {
      const txt = (el.innerText || el.value || '').replace(/\s+/g, ' ').trim()
      if (!re.test(txt) || !banner(el)) continue
      const r = el.getBoundingClientRect()
      if (r.width === 0 || r.height === 0) continue
      el.click()
      return txt
    }
    return null
  }).catch(() => null)
  if (clic) await pag.waitForTimeout(500)
  return clic
}

async function cargar(pag, url) {
  await pag.goto(url, {waitUntil: 'domcontentloaded', timeout: 30000})
  await pag.waitForLoadState('networkidle', {timeout: 8000}).catch(() => {})
  return cerrarCookies(pag)
}

// Se ejecuta dentro de la página. No puede usar variables de Node.
function extraerDom(limites) {
  const T = (s, n) => {
    const t = String(s || '').replace(/\s+/g, ' ').trim()
    return n && t.length > n ? t.slice(0, n) + '…' : t
  }
  const abs = (h) => {
    try {
      return new URL(h, location.href).href
    } catch (e) {
      return null
    }
  }
  const meta = {}
  for (const m of document.querySelectorAll('meta[name],meta[property]')) {
    const k = (m.getAttribute('property') || m.getAttribute('name') || '').toLowerCase()
    if (/^(description|keywords|og:|twitter:)/.test(k) && !(k in meta)) meta[k] = T(m.getAttribute('content'), 500)
  }
  const cab = (sel, n) => [...document.querySelectorAll(sel)].slice(0, n).map((e) => T(e.innerText, 200)).filter(Boolean)
  const raiz = document.querySelector('main') || document.querySelector('article') || document.body
  const pie = document.querySelector('footer')

  const enlaces = []
  for (const a of document.querySelectorAll('a[href]')) {
    if (enlaces.length >= limites.enlaces) break
    const h = abs(a.getAttribute('href'))
    if (h) enlaces.push({href: h, texto: T(a.innerText || a.getAttribute('aria-label') || a.title, 80)})
  }
  const nav = []
  for (const a of document.querySelectorAll('header a[href], nav a[href]')) {
    if (nav.length >= 60) break
    const t = T(a.innerText, 60)
    if (t) nav.push({texto: t, href: abs(a.getAttribute('href'))})
  }

  const contacto = {telefono: [], whatsapp: [], email: [], redes: []}
  const anadir = (lista, v) => {
    if (v && !lista.includes(v)) lista.push(v)
  }
  const RED = /^https?:\/\/(?:[a-z0-9-]+\.)?(?:facebook\.com|instagram\.com|linkedin\.com|tiktok\.com|youtube\.com|youtu\.be|x\.com|twitter\.com|pinterest\.[a-z.]+|threads\.net)(?:[\/?#]|$)/i
  for (const e of enlaces) {
    const h = e.href
    if (/^tel:/i.test(h)) anadir(contacto.telefono, decodeURIComponent(h.replace(/^tel:/i, '')).trim())
    else if (/^mailto:/i.test(h)) anadir(contacto.email, h.replace(/^mailto:/i, '').split('?')[0].trim())
    else if (/wa\.me\/|api\.whatsapp\.com|whatsapp\.com\/send/i.test(h)) anadir(contacto.whatsapp, h.split('?')[0])
    else if (RED.test(h)) anadir(contacto.redes, h.split('?')[0])
  }
  const direcciones = [...document.querySelectorAll('address')].map((e) => T(e.innerText, 300)).filter(Boolean)

  const jsonld = []
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      for (const it of [].concat(JSON.parse(s.textContent))) {
        for (const x of [].concat(it && it['@graph'] ? it['@graph'] : [it])) {
          const tipo = [].concat((x && x['@type']) || []).join(' ')
          if (jsonld.length < 10 && /Organization|LocalBusiness|Corporation|Store|Service|Place|Restaurant|Brand/i.test(tipo))
            jsonld.push(x)
        }
      }
    } catch (e) {
      /* JSON-LD roto: se ignora */
    }
  }

  const transparente = (c) => !c || c === 'rgba(0, 0, 0, 0)' || c === 'transparent'
  const fondo = (el) => {
    for (let e = el; e; e = e.parentElement) {
      const c = getComputedStyle(e).backgroundColor
      if (!transparente(c)) return c
    }
    return 'rgb(255, 255, 255)'
  }
  const cuerpo = getComputedStyle(document.body)
  const estilos = [{rol: 'fondo', fondo: fondo(document.body), texto: cuerpo.color, fuente: cuerpo.fontFamily,
    area: innerWidth * innerHeight}]
  const roles = [
    ['cabecera', 'header, nav', 6],
    ['cta', 'a[class*="btn" i], a[class*="button" i], a[class*="boton" i], a[class*="cta" i], button, ' +
      'input[type="submit"], [role="button"], [class*="cta" i]', 60],
    ['enlace', 'main a[href], article a[href], p a[href]', 20],
    ['titulo', 'h1, h2', 30],
    ['cuerpo', 'p', 20],
  ]
  for (const [rol, sel, tope] of roles) {
    let n = 0
    for (const el of document.querySelectorAll(sel)) {
      if (n >= tope) break
      const r = el.getBoundingClientRect()
      const cs = getComputedStyle(el)
      if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden' || cs.display === 'none') continue
      estilos.push({rol, fondo: rol === 'cta' ? (transparente(cs.backgroundColor) ? null : cs.backgroundColor) : fondo(el),
        texto: cs.color, fuente: cs.fontFamily, area: Math.round(r.width * r.height), muestra: T(el.innerText, 40)})
      n++
    }
  }

  const fuentesCss = []
  for (const hoja of document.styleSheets) {
    let reglas
    try {
      reglas = hoja.cssRules
    } catch (e) {
      continue // hoja de otro origen: no se puede leer
    }
    for (const r of reglas) {
      if (fuentesCss.length >= 60) break
      if (/^@font-face/.test(r.cssText))
        fuentesCss.push({familia: r.style.getPropertyValue('font-family').replace(/["']/g, '').trim(),
          src: T(r.style.getPropertyValue('src'), 200)})
    }
  }
  const googleFonts = [...document.querySelectorAll('link[href*="fonts.googleapis"]')].map((l) => l.href)

  const logos = []
  const enCab = (el) => el.closest('header, nav, [class*="logo" i], [id*="logo" i]')
  for (const el of document.querySelectorAll('img, svg')) {
    if (logos.length >= 12) break
    const propio = [el.getAttribute('class'), el.id, el.getAttribute('alt'), el.getAttribute('src'),
      el.getAttribute('aria-label')].join(' ')
    const a = el.closest('a[href]')
    const esInicio = !!a && new URL(a.href, location.href).pathname === '/'
    if (!enCab(el) || !(/logo/i.test(propio) || esInicio)) continue
    if (el.tagName.toLowerCase() === 'svg') {
      logos.push({origen: 'header-svg', markup: el.outerHTML.slice(0, 300000)})
    } else {
      const src = abs(el.currentSrc || el.getAttribute('src'))
      if (src && !/^data:/i.test(src)) logos.push({origen: 'header-img', src, alt: T(el.getAttribute('alt'), 80)})
    }
  }
  for (const [origen, sel] of [['og:image', 'meta[property="og:image"]'], ['apple-touch-icon', 'link[rel~="apple-touch-icon"]'],
    ['favicon', 'link[rel~="icon"]']]) {
    const el = document.querySelector(sel)
    const src = el && abs(el.getAttribute('content') || el.getAttribute('href'))
    if (src) logos.push({origen, src})
  }

  return {
    titulo: T(document.title, 200), meta, headings: {h1: cab('h1', 20), h2: cab('h2', 40), h3: cab('h3', 40)},
    texto: (raiz ? raiz.innerText : '').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').slice(0, limites.texto),
    pie: pie ? T(pie.innerText, 1500) : '', nav, enlaces, contacto, direcciones, jsonld, estilos,
    fuentesCss, googleFonts, logos,
  }
}

// Enlaces internos del mismo dominio, priorizados. Se queda con los N mejores.
function elegirEnlaces(enlaces, host, max, visitadas) {
  const h = host.replace(/^www\./, '')
  const candidatos = new Map()
  for (const e of enlaces) {
    let u
    try {
      u = new URL(e.href)
    } catch (x) {
      continue
    }
    if (!/^https?:$/.test(u.protocol) || u.hostname.replace(/^www\./, '') !== h) continue
    if (EXCLUIR.test(u.pathname)) continue
    const n = normaUrl(u.href)
    if (visitadas.has(n) || candidatos.has(n)) continue
    const txt = sinAcentos(`${u.pathname} ${e.texto}`)
    let pts = 0
    for (const [re, p] of PRIORIDAD) if (re.test(txt)) pts = Math.max(pts, p)
    candidatos.set(n, pts)
  }
  return [...candidatos.entries()].sort((a, b) => b[1] - a[1]).slice(0, max).map((x) => x[0])
}

async function capturar(pag, ruta, cliente) {
  await pag.evaluate(async () => {
    const paso = Math.max(400, Math.round(innerHeight * 0.8))
    for (let y = 0, i = 0; y < document.body.scrollHeight && i < 40; y += paso, i++) {
      window.scrollTo(0, y)
      await new Promise((r) => setTimeout(r, 60)) // deja cargar las imágenes perezosas
    }
    window.scrollTo(0, 0)
  })
  const alto = await pag.evaluate(() => Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0))
  const h = Math.max(1, Math.min(alto, ALTO_MAX))
  await pag.screenshot({path: ruta, fullPage: true, clip: {x: 0, y: 0, width: pag.viewportSize().width, height: h}})
  return {archivo: relCliente(cliente, ruta), alto: h, alto_total: alto}
}

async function visitar(ctxE, ctxM, url, id, capDir, cliente) {
  const p = {url, url_final: null, ok: false, error: null, error_movil: null, cookies: null, capturas: {}, datos: null}
  const pag = await ctxE.newPage()
  try {
    p.cookies = await cargar(pag, url)
    p.url_final = pag.url()
    p.datos = await pag.evaluate(extraerDom, {enlaces: 500, texto: TEXTO_MAX})
    p.capturas.escritorio = await capturar(pag, path.join(capDir, `p${id}-escritorio.png`), cliente)
    p.ok = true
  } catch (e) {
    p.error = recorta(e.message, 300)
  } finally {
    await pag.close().catch(() => {})
  }
  if (!p.ok) return p
  const mov = await ctxM.newPage()
  try {
    await cargar(mov, url)
    p.capturas.movil = await capturar(mov, path.join(capDir, `p${id}-movil.png`), cliente)
  } catch (e) {
    p.error_movil = recorta(e.message, 300)
  } finally {
    await mov.close().catch(() => {})
  }
  return p
}

async function guardarLogos(ctx, paginas, dirLogos, dominio, cliente) {
  const cands = []
  for (const p of paginas) if (p.ok) for (const l of p.datos.logos) cands.push({...l, pagina: p.url_final || p.url})
  fs.mkdirSync(dirLogos, {recursive: true})
  const out = []
  const vistos = new Set()
  for (const c of cands) {
    if (out.length >= LOGOS_MAX) break
    try {
      let buf, ext
      if (c.markup) {
        ext = 'svg'
        buf = Buffer.from(/xmlns=/.test(c.markup) ? c.markup : c.markup.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"'))
      } else {
        const r = await ctx.request.get(c.src, {timeout: 15000})
        if (!r.ok()) continue
        ext = EXT[(r.headers()['content-type'] || '').split(';')[0].trim().toLowerCase()]
        if (!ext) continue
        buf = await r.body()
        if (buf.length > LOGO_MAX_BYTES) continue
      }
      const h = crypto.createHash('sha1').update(buf).digest('hex')
      if (vistos.has(h)) continue
      vistos.add(h)
      const archivo = path.join(dirLogos, `${slug(dominio)}-${slug(c.origen)}-${out.length + 1}.${ext}`)
      fs.writeFileSync(archivo, buf)
      out.push({archivo: relCliente(cliente, archivo), origen: c.origen, url: c.src || '(svg en línea)', pagina: c.pagina,
        alt: c.alt || null})
    } catch (e) {
      /* un logo que no se puede bajar no tumba el resto */
    }
  }
  return out
}

function textoMd(s) {
  const L = [`# Web de ${s.dominio}`, '', `Leída el ${s.fecha}. Páginas leídas: ${s.paginas.filter((p) => p.ok).length} de ` +
    `${s.paginas.length} (hasta ${s.max_paginas} internas).`, '']
  const contactos = {telefono: new Set(), whatsapp: new Set(), email: new Set(), redes: new Set()}
  for (const p of s.paginas) if (p.ok) for (const k of Object.keys(contactos)) for (const v of p.datos.contacto[k]) contactos[k].add(v)
  L.push('## Contacto detectado', '')
  for (const [k, v] of Object.entries(contactos)) L.push(`- ${k}: ${[...v].join(' · ') || '—'}`)
  L.push('')
  for (const [i, p] of s.paginas.entries()) {
    L.push(`## Página ${i + 1}: ${p.datos ? p.datos.titulo || '(sin título)' : 'no se pudo leer'}`, '', `- URL: ${p.url_final || p.url}`)
    if (!p.ok) {
      L.push(`- Error: ${p.error}`, '')
      continue
    }
    const d = p.datos
    if (d.meta.description) L.push(`- Descripción: ${d.meta.description}`)
    if (d.headings.h1.length) L.push(`- H1: ${d.headings.h1.join(' | ')}`)
    if (d.headings.h2.length) L.push(`- H2: ${d.headings.h2.join(' | ')}`)
    if (d.headings.h3.length) L.push(`- H3: ${d.headings.h3.slice(0, 20).join(' | ')}`)
    if (d.nav.length) L.push(`- Navegación: ${[...new Set(d.nav.map((x) => x.texto))].join(' | ')}`)
    if (p.capturas.escritorio) L.push(`- Captura escritorio: ${p.capturas.escritorio.archivo}`)
    if (p.capturas.movil) L.push(`- Captura móvil: ${p.capturas.movil.archivo}`)
    L.push('', '### Texto principal', '', d.texto, '')
    if (d.pie) L.push('### Pie de página', '', d.pie, '')
  }
  return L.join('\n') + '\n'
}

async function rastrear(browser, urlInicial, opt) {
  const inicio = new URL(urlInicial)
  const dominio = inicio.hostname
  const carpeta = path.join(opt.cliente, 'marca', 'web', dominio)
  const capDir = path.join(carpeta, 'capturas')
  fs.mkdirSync(capDir, {recursive: true})
  const ctxE = await browser.newContext({viewport: ESCRITORIO, locale: 'es-ES', deviceScaleFactor: 1})
  const ctxM = await browser.newContext({viewport: MOVIL, locale: 'es-ES', isMobile: true, deviceScaleFactor: 1})
  try {
    const paginas = []
    const pendientes = [normaUrl(inicio.href)]
    const visitadas = new Set()
    while (pendientes.length && paginas.length < opt.maxPaginas + 1) {
      const url = pendientes.shift()
      if (visitadas.has(url)) continue
      visitadas.add(url)
      const p = await visitar(ctxE, ctxM, url, String(paginas.length + 1).padStart(2, '0'), capDir, opt.cliente)
      paginas.push(p)
      if (paginas.length === 1 && p.ok)
        pendientes.push(...elegirEnlaces(p.datos.enlaces, inicio.hostname, opt.maxPaginas, visitadas))
    }
    const logos = await guardarLogos(ctxE, paginas, path.join(opt.cliente, 'marca', 'logos'), dominio, opt.cliente)
    const salida = {dominio, url_inicial: urlInicial, fecha: new Date().toISOString(), max_paginas: opt.maxPaginas,
      logos, paginas}
    fs.writeFileSync(path.join(carpeta, 'paginas.json'), JSON.stringify(salida, null, 2) + '\n')
    fs.writeFileSync(path.join(carpeta, 'texto.md'), textoMd(salida))
    const ok = paginas.filter((p) => p.ok).length
    console.log(`${dominio}: ${ok} de ${paginas.length} páginas leídas · logos: ${logos.length} · ${carpeta}`)
    return {dominio, ok, total: paginas.length}
  } finally {
    await ctxE.close()
    await ctxM.close()
  }
}

async function main() {
  const opt = argumentos(process.argv.slice(2))
  const browser = await lanzar(opt.canal)
  const resumen = []
  try {
    for (const u of opt.urls) {
      try {
        resumen.push(await rastrear(browser, u, opt))
      } catch (e) {
        console.error(`Fallo en ${u}: ${e.message.split('\n')[0]}`)
        resumen.push({dominio: u, ok: 0, total: 0})
      }
    }
  } finally {
    await browser.close()
  }
  process.exitCode = resumen.some((r) => r.ok > 0) ? 0 : 1
}

main().catch((e) => {
  console.error(`Error: ${e.message}`)
  process.exitCode = 1
})
