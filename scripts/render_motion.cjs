#!/usr/bin/env node
'use strict'
// Dibuja una plantilla de motion graphics fotograma a fotograma (window.seek(t)) y la codifica con ffmpeg.
// Lo llama motion.py; no se usa a mano. Una sola página del navegador por render.
//
//   node render_motion.cjs --html P.html --salida X --ancho W --alto H --duracion D --fps F --modo opaco|alfa|foto
//        [--intervalos I.json] [--t T]
//
//   opaco : MP4 H.264 (yuv420p). Los fotogramas van por tubería como JPEG (más rápido que PNG; el vídeo es opaco).
//   alfa  : MOV ProRes 4444 con alfa (yuva444p10le). Fotogramas PNG con fondo transparente (omitBackground).
//           --intervalos: lista [[ini, fin], …] en segundos. Fuera de esos tramos no se fotografía nada: se
//           repite un PNG totalmente transparente (sin trabajo de navegador).
//   foto  : un PNG en --t (fotograma fijo para revisar con Read).

const fs = require('node:fs')
const path = require('node:path')
const zlib = require('node:zlib')
const {spawn} = require('node:child_process')
const {lanzar} = require('./navegador.cjs')

function argumentos(argv) {
  const o = {html: null, salida: null, ancho: null, alto: null, duracion: null, fps: 30, modo: 'opaco', intervalos: null, t: 0}
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    const valor = () => {
      if (i + 1 >= argv.length) throw new Error(`Falta valor para ${a}`)
      return argv[++i]
    }
    if (a === '--html') o.html = path.resolve(valor())
    else if (a === '--salida') o.salida = path.resolve(valor())
    else if (a === '--ancho') o.ancho = Number(valor())
    else if (a === '--alto') o.alto = Number(valor())
    else if (a === '--duracion') o.duracion = Number(valor())
    else if (a === '--fps') o.fps = Number(valor())
    else if (a === '--modo') o.modo = valor()
    else if (a === '--intervalos') o.intervalos = path.resolve(valor())
    else if (a === '--t') o.t = Number(valor())
    else throw new Error(`Opción desconocida: ${a}`)
  }
  if (!o.html || !o.salida || !o.ancho || !o.alto) throw new Error('Faltan --html, --salida, --ancho o --alto')
  if (!['opaco', 'alfa', 'foto'].includes(o.modo)) throw new Error(`Modo no válido: ${o.modo}`)
  if (o.modo !== 'foto' && (!(o.duracion > 0) || !(o.fps > 0))) throw new Error('Hace falta --duracion > 0 y --fps > 0')
  return o
}

// CRC-32 para el PNG vacío (zlib.crc32 existe en Node moderno; si no, tabla propia)
const TABLA_CRC = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()
function crc32(buf) {
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i++) c = TABLA_CRC[(c ^ buf[i]) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
function trozo(tipo, datos) {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(datos.length)
  const td = Buffer.concat([Buffer.from(tipo, 'ascii'), datos])
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(td))
  return Buffer.concat([len, td, crc])
}
// PNG RGBA de w×h totalmente transparente (todos los canales a 0)
function pngVacio(w, h) {
  const cab = Buffer.alloc(13)
  cab.writeUInt32BE(w, 0)
  cab.writeUInt32BE(h, 4)
  cab[8] = 8   // profundidad de bits
  cab[9] = 6   // RGBA
  const filas = Buffer.alloc((w * 4 + 1) * h)   // filtro 0 + ceros en cada fila
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    trozo('IHDR', cab),
    trozo('IDAT', zlib.deflateSync(filas, {level: 1})),
    trozo('IEND', Buffer.alloc(0)),
  ])
}

function argsFfmpeg(o) {
  const base = ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(o.fps)]
  if (o.modo === 'alfa') {
    // -qscale:v fijo: sin él prores_ks hace una búsqueda de tasa y tarda ~4 veces más (medido). 4 ≈ calidad alta.
    return [...base, '-c:v', 'png', '-i', '-', '-c:v', 'prores_ks', '-profile:v', '4444', '-qscale:v', '4',
      '-pix_fmt', 'yuva444p10le', '-r', String(o.fps), o.salida]
  }
  // JPEG de entrada es de rango completo: se pasa a rango limitado (tv) para que el MP4 sea estándar.
  return [...base, '-c:v', 'mjpeg', '-i', '-', '-c:v', 'libx264', '-preset', 'faster', '-crf', '17',
    '-vf', 'scale=out_range=tv,format=yuv420p', '-movflags', '+faststart', '-r', String(o.fps), o.salida]
}

async function main() {
  const o = argumentos(process.argv.slice(2))
  const html = fs.readFileSync(o.html, 'utf8')
  const intervalos = o.intervalos ? JSON.parse(fs.readFileSync(o.intervalos, 'utf8')) : null
  fs.mkdirSync(path.dirname(o.salida), {recursive: true})
  const enRango = (t) => !intervalos || intervalos.some(([a, b]) => t >= a - 1e-6 && t <= b + 1e-6)

  const navegador = await lanzar('kit')
  const avisos = []
  let errorPagina = null
  try {
    const pag = await navegador.newPage({viewport: {width: o.ancho, height: o.alto}, deviceScaleFactor: 1})
    pag.on('pageerror', (e) => { errorPagina = errorPagina || e.message })
    pag.on('console', (m) => { if (m.type() === 'error') avisos.push(`consola: ${m.text()}`) })
    await pag.setContent(html, {waitUntil: 'load', timeout: 60000})
    await pag.waitForFunction(() => window.__listo === true, null, {timeout: 120000})
    const fallo = await pag.evaluate(() => window.__error || null)
    if (fallo) throw new Error(fallo)
    for (const a of await pag.evaluate(() => window.__avisos || [])) console.log(`AVISO ${a}`)
    if (errorPagina) throw new Error(`error en la página: ${errorPagina}`)

    if (o.modo === 'foto') {
      await pag.evaluate((t) => window.seek(t), o.t)
      await pag.screenshot({path: o.salida, type: 'png'})
      console.log(`→ ${o.salida}`)
      return
    }

    const total = Math.round(o.duracion * o.fps)
    const vacio = o.modo === 'alfa' ? pngVacio(o.ancho, o.alto) : null
    const ff = spawn('ffmpeg', argsFfmpeg(o), {stdio: ['pipe', 'inherit', 'inherit']})
    let errorFfmpeg = null
    ff.on('error', (e) => { errorFfmpeg = e.message })
    ff.stdin.on('error', () => {})   // si ffmpeg muere, el cierre de abajo lo reporta
    const cierre = new Promise((ok) => ff.on('close', ok))
    const t0 = Date.now()
    let capturados = 0, ultimo = -1
    for (let i = 0; i < total; i++) {
      const t = i / o.fps
      let buf
      if (enRango(t)) {
        await pag.evaluate((s) => window.seek(s), t)
        buf = await pag.screenshot(o.modo === 'alfa' ? {type: 'png', omitBackground: true} : {type: 'jpeg', quality: 95})
        capturados++
      } else {
        buf = vacio
      }
      if (!ff.stdin.write(buf)) await new Promise((ok) => ff.stdin.once('drain', ok))
      const pct = Math.floor((100 * (i + 1)) / total)
      if (pct >= ultimo + 10) { ultimo = pct; process.stdout.write(`  ${pct} %\n`) }
    }
    ff.stdin.end()
    const codigo = await cierre
    if (errorFfmpeg) throw new Error(`no se pudo ejecutar ffmpeg: ${errorFfmpeg}`)
    if (codigo !== 0) throw new Error(`ffmpeg terminó con código ${codigo}`)
    const seg = (Date.now() - t0) / 1000
    console.log(`→ ${o.salida}: ${total} fotogramas (${capturados} dibujados, ${total - capturados} vacíos), ${seg.toFixed(1)} s de render`)
  } finally {
    await navegador.close()
  }
}

main().catch((e) => {
  console.error(`Error: ${e.message}`)
  process.exitCode = 1
})
