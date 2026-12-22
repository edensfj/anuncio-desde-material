# pieza.json: línea de tiempo de la pieza (fase 3)

`componer.py planear` la genera a partir de `guion.json`, `marca/marca-inferida.json`, `banco/catalogo.json` y la toma de voz. Hay una pieza por formato: `campañas/<c>/montaje/<formato>/pieza.json`, con el formato escrito con guion (`9x16`, `1x1`, `4x5` o `16x9`).
`motion.py` dibuja las capas HTML y `componer.py render` monta, mezcla y exporta. Todos los tiempos van en segundos, medidos desde el inicio de la pieza. Todas las rutas son absolutas.

```jsonc
{
  "version": 1,
  "formato": "9:16",            // 9:16 → 1080×1920 · 1:1 → 1080×1080 · 4:5 → 1080×1350 · 16:9 → 1920×1080
  "ancho": 1080, "alto": 1920, "fps": 30,
  "duracion": 30.4,
  "zona_segura": {"arriba": 0.10, "abajo": 0.18, "lados": 0.06},   // fracción del alto o del ancho; el texto no entra en ella

  "marca": {
    "nombre": "…",
    "paleta": {"primario": "#…", "secundario": "#…", "acento": "#…", "fondo": "#…", "texto": "#…"},
    "tipografias": {
      "titulos": {"familia": "Montserrat", "archivo": "/…/marca/fuentes/Montserrat-ExtraBold.woff2", "peso": 800},
      "cuerpo":  {"familia": "Inter",      "archivo": "/…/marca/fuentes/Inter-Regular.woff2",       "peso": 400}
    },
    "logo": "/…/marca/logos/logo.png",          // o null
    "contacto": {"telefono": "…", "whatsapp": "…", "web": "…", "email": "…", "direccion": "…", "redes": {}}
  },

  "voz":    {"archivo": "/…/voz/toma-002/Locucion.wav", "inicio": 0.0},           // o null si la pieza no tiene locución
  "musica": {"archivo": "/…/montaje/musica.wav", "bajo_voz_db": 24, "duck_db": 3},  // o null

  "base": [   // pista de fondo, de pantalla completa y contigua: cada elemento empieza donde acaba el anterior (sin huecos)
    {"tipo": "clip", "id": "a2aa0a62cc-s01", "bloque": "b03",
     "archivo": "/…/entrada/video.mp4",          // siempre el ORIGINAL, nunca el proxy
     "entrada": 1.20, "salida": 4.80,            // tramo dentro del archivo
     "inicio": 7.70, "fin": 11.30,               // posición en la pieza (fin − inicio = (salida − entrada) / velocidad)
     "velocidad": 1.0,
     "encuadre": {"modo": "foco", "x": 0.5, "y": 0.45, "zoom": 1.0},  // modos: centro | foco | relleno-desenfocado
     "movimiento": "ninguno",                    // ninguno | acercar | alejar (zoom lento de 1.0 a 1.08)
     "transicion_entrada": {"tipo": "fundido", "duracion": 0.3}},
    {"tipo": "motion", "plantilla": "titulos-escalonados", "bloque": "b01",
     "inicio": 0.0, "fin": 3.53, "datos": {"lineas": ["¿Tu calentador", "no enciende?"], "destacar": [1]},
     "transicion_entrada": {"tipo": "corte", "duracion": 0}},
    {"tipo": "imagen", "archivo": "/…/imagen.jpg", "bloque": "b04", "inicio": 11.3, "fin": 14.0,
     "encuadre": {"modo": "relleno-desenfocado"}, "movimiento": "acercar",
     "transicion_entrada": {"tipo": "barrido", "duracion": 0.35}}
  ],

  "superior": [  // capas transparentes encima de la base (cartelas sobre clips, logo)
    {"tipo": "cartela", "plantilla": "cartela-inferior", "bloque": "b03",
     "inicio": 8.0, "fin": 11.0, "datos": {"titulo": "Revisión completa", "subtitulo": "en una sola visita"}},
    {"tipo": "logo", "inicio": 3.5, "fin": 26.0, "datos": {"posicion": "arriba-derecha", "opacidad": 0.9}}
  ],

  "subtitulos": {
    "activo": true,
    "estilo": "palabra-activa",                  // palabra-activa (la palabra que suena se resalta) | frase
    "max_palabras": 4,
    "palabras": [{"t0": 0.10, "t1": 0.42, "texto": "¿Tu"}]   // tiempos en la pieza (tiempos de la voz + voz.inicio)
  },

  "salida": {"carpeta": "/…/montaje/9x16", "final": "/…/final/<campaña>-9x16.mp4"}
}
```

## Plantillas (`plantillas/<nombre>.html`): `motion.py` las dibuja con los colores y tipografías de `marca`

| plantilla | capa | datos |
|---|---|---|
| `titulos-escalonados` | base | `lineas[]` (2–4), `destacar[]` (índices de las líneas en color acento), `fondo` (`primario` \| `fondo` \| `degradado`) |
| `palabra-clave` | base o superior | `palabra`, `antes`, `despues` |
| `lista-check` | base | `titulo`, `items[]` (2–4) |
| `cifra-oferta` | base | `valor` («$150.000»), `etiqueta`, `nota` |
| `cta-final` | base | `titulo`, `subtitulo`, `boton` y, de `marca.contacto`, los que existan (whatsapp, telefono, web), más el logo |
| `cartela-inferior` | superior | `titulo`, `subtitulo` |
| `transicion-barrido` | base, elemento corto (0,37 s) justo antes del `cta` | sin datos; usa el color primario de la marca. **Nota (correcciones de calidad): ya no se planea en la base; el barrido es un elemento de la capa `superior` (ver abajo). La plantilla queda sin uso desde `planear`.** |

## Transiciones (`transicion_entrada.tipo`)
`corte` (0 s) · `fundido` · `deslizar-izquierda` · `deslizar-arriba` · `zoom` (estas cuatro con `xfade`) · `barrido` (una franja animada del color primario cubre el cambio).

> **Nota (correcciones de calidad, barrido):** el corte al `cta` es un corte seco en la base. Encima, en la capa `superior`, va una franja `{"tipo": "barrido", "inicio": c − 8/30, "fin": c + 8/30, "datos": {"pivote": c}}` (c = inicio del `cta`): 0,53 s en total, centrados en el corte. Entra por la izquierda, cubre toda la pantalla en `pivote` y sale por la derecha. Es de color primario con un borde de acento a cada lado y va debajo de logo, cartelas y subtítulos. No añade duración: la base sigue contigua y la pieza dura lo que sumen sus bloques.
Una transición de duración d se solapa d segundos con el final del elemento anterior. `componer.py` recalcula el encadenado para que la duración total no cambie.

## Contratos entre scripts
- `motion.py base --pieza P --indice i --salida X.mp4` dibuja el elemento `base[i]` de tipo motion: MP4 H.264 opaco con el tamaño, los fps y la duración `fin − inicio`.
- `motion.py superior --pieza P --salida X.mov` dibuja toda la capa superior (cartelas, logo y subtítulos) durante toda la pieza: MOV ProRes 4444 con alfa (`yuva444p10le`), tamaño de la pieza.
- `motion.py muestra --plantilla N --formato 9:16 --marca marca-inferida.json --salida X.png [--t 1.2]` produce un fotograma fijo de una plantilla, para revisarla con Read.
- Las plantillas exponen `window.seek(t)` y son deterministas: el mismo `t` produce siempre el mismo fotograma. No usan relojes, CSS animado por tiempo real ni recursos de red; todo va incrustado o es local.

## Campos añadidos por componer.py (solo se añade; lo anterior no cambia)

- **Tiempos a fotogramas.** Todos los `inicio`/`fin` son múltiplos de 1/30 s (6 decimales en el JSON). `motion.py` dibuja
  `round(fin − inicio, 4) × fps` fotogramas, así que la suma de la base es exacta.
- **Nota (correcciones de calidad):** el bloque `barrido` ya no existe en `bloques` ni en la base; el barrido sale de `superior` (ver arriba) y la pieza pierde los 0,37 s que antes añadía.
- **`bloques`** (raíz): `[{id, rol, inicio, fin}]` en orden, con el bloque `barrido` (`<id-cta>-barrido`, rol `barrido`) antes
  del `cta`. Sirve para montar la voz (cada bloque tiene su tramo de audio o silencio) y para la hoja de revisión.
- **`voz.toma`** y **`voz.segmentos`**: `[{bloque, pieza_inicio, pieza_fin, archivo_inicio, archivo_fin}]`. Cada bloque con
  locución toma `[archivo_inicio, archivo_fin)` de la toma (incluye la pausa hasta la siguiente toma) y se coloca en
  `pieza_inicio`; si el bloque es más largo (cartelas), el resto es silencio. `voz.inicio` sigue en 0.
- **`marca.tipografias.{titulos,cuerpo}.archivo`**: ruta absoluta del archivo descargado (`motion.py fuentes`), o `null` si no hay.
- **`base[].encuadre_motivo`** (clips): por qué se eligió `foco`, `centro` o `relleno-desenfocado`. El relleno se usa si el
  recorte perdería más del 60 % del ancho o del alto (medido por relación de aspecto).
- **`base[].velocidad`** (clips): entre 0,85 y 1. Por debajo, el reparto encadena el siguiente clip (si no basta, se repite
  alguno y se avisa).
- **`superior[]` cartela**: `datos.y` = 0,58 de la zona segura por defecto; 0,45 si hay subtítulos activos (no se tapan). No
  hay cartelas en el bloque `cta`.
- **`musica`**: el WAV sale de `musica.cjs` (`lofi` o `synthwave` según el tono) con la duración de la pieza y se reutiliza
  entre formatos. `montaje/musica.json` guarda género y duración.
- **Render**: la mezcla de audio (voz + música con ducking, −14 LUFS y −1 dBTP en dos pasadas) se hace aparte en
  `partes/mezcla.wav`; la codificación final es una sola pasada.


## Correcciones de calidad (campos y comportamiento nuevos)

- **`subtitulos.palabras`**: cada entrada es una unidad del texto escrito de `locucion` (con su ortografía, signos y teléfonos tal cual), no la transcripción. Los tiempos salen de alinear la transcripción de la toma con las palabras habladas de cada bloque (`voz.expandir_locucion` en los dos lados, `difflib.SequenceMatcher`); las unidades no emparejadas se reparten por caracteres entre los anclajes vecinos. Un teléfono es una sola unidad. `planear` informa de cuántas se anclaron y cuántas se interpolaron.
- **`subtitulos.ocultos`**: intervalos `[inicio, fin]` de los bloques de motion con texto (`titulos-escalonados`, `palabra-clave`, `lista-check`, `cifra-oferta`, `cta-final`). No llevan subtítulos; `planear --subtitulos-en-motion` lo fuerza. Los grupos se cortan en el borde de cada intervalo.
- **`marca.logo`**: si el logo tiene menos de 2:1 de contraste con el fondo donde va (luminancia media de sus píxeles opacos, `logo_lum` en `PZ_MARCA`), se pone sobre una placa redondeada (blanca o el color oscuro de la paleta, la que más contraste dé). No se recolorea nunca. La marca de agua se compara con el color primario de la pieza.
- **`cta-final`**: `datos` = `{titulo, subtitulo, boton}`. `componer.py` ya no pasa el teléfono como subtítulo: un texto de pantalla que repite un dato de contacto (mismos dígitos, o los últimos 7) se descarta. El contacto que se muestra sale de `marca.contacto` en la plantilla.
- **Caché de render**: la huella de cada parte motion incluye la plantilla, `nucleo.js`, `nucleo.css`, `motion.py` y `render_motion.cjs`, así que cambiar una plantilla invalida sus fotogramas.
