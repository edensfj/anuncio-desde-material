'use strict'
// Lanzamiento común del navegador para las herramientas de marca.
// Usa Playwright y el Chromium del kit de edición (REELS_CODEX_KIT o ~/.reels-codex). Si falla, prueba Google Chrome
// del sistema. Sin shell: todo se lanza con opciones de Playwright.

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const KIT = path.resolve(process.env.REELS_CODEX_KIT || path.join(os.homedir(), '.reels-codex'))
const CHROME_SISTEMA = '/usr/bin/google-chrome-stable'

if (!process.env.PLAYWRIGHT_BROWSERS_PATH && fs.existsSync(path.join(KIT, 'navegadores')))
  process.env.PLAYWRIGHT_BROWSERS_PATH = path.join(KIT, 'navegadores')

function playwright() {
  try {
    return require('playwright')
  } catch (e) {
    return require(path.join(KIT, 'node', 'node_modules', 'playwright'))
  }
}

// canal: «kit» (por defecto: Chromium del kit y, si falla, Chrome del sistema) o «chrome» (solo Chrome del sistema).
async function lanzar(canal = 'kit') {
  const {chromium} = playwright()
  let opciones
  if (canal === 'chrome') opciones = [{executablePath: CHROME_SISTEMA}]
  else if (canal === 'kit') opciones = fs.existsSync(CHROME_SISTEMA) ? [{}, {executablePath: CHROME_SISTEMA}] : [{}]
  else throw new Error(`Canal de navegador no válido: «${canal}» (usa kit o chrome)`)
  let ultimo = null
  for (const o of opciones) {
    try {
      return await chromium.launch({headless: true, ...o})
    } catch (e) {
      ultimo = e
    }
  }
  throw new Error(`No se pudo abrir el navegador: ${ultimo ? ultimo.message.split('\n')[0] : 'sin motivo'}`)
}

module.exports = {lanzar, playwright, KIT}
