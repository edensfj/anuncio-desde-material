#!/usr/bin/env node
'use strict'
// Renderiza un HTML local a PNG con el navegador del kit. Lo usa marca.py muestra para el tablero de marca.
//
//   node captura_html.cjs --html RUTA.html --salida RUTA.png [--ancho 1200] [--canal kit|chrome]

const path = require('node:path')
const {pathToFileURL} = require('node:url')
const {lanzar} = require('./navegador.cjs')

function argumentos(argv) {
  const o = {html: null, salida: null, ancho: 1200, canal: 'kit'}
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    const valor = () => {
      if (i + 1 >= argv.length) throw new Error(`Falta valor para ${a}`)
      return argv[++i]
    }
    if (a === '--html') o.html = path.resolve(valor())
    else if (a === '--salida') o.salida = path.resolve(valor())
    else if (a === '--ancho') o.ancho = Number(valor())
    else if (a === '--canal') o.canal = valor()
    else throw new Error(`Opción desconocida: ${a}`)
  }
  if (!o.html || !o.salida) throw new Error('Faltan --html y --salida')
  if (!Number.isInteger(o.ancho) || o.ancho < 320 || o.ancho > 3840) throw new Error('--ancho fuera de rango (320–3840)')
  return o
}

async function main() {
  const o = argumentos(process.argv.slice(2))
  const browser = await lanzar(o.canal)
  try {
    const pag = await browser.newPage({viewport: {width: o.ancho, height: 800}, deviceScaleFactor: 1})
    await pag.goto(pathToFileURL(o.html).href, {waitUntil: 'load', timeout: 30000})
    await pag.waitForLoadState('networkidle', {timeout: 8000}).catch(() => {})
    await pag.evaluate(() => document.fonts.ready)
    await pag.screenshot({path: o.salida, fullPage: true})
    console.log(`→ ${o.salida}`)
  } finally {
    await browser.close()
  }
}

main().catch((e) => {
  console.error(`Error: ${e.message}`)
  process.exitCode = 1
})
