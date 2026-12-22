---
name: anuncio-desde-material
description: "Crea un anuncio, reel o pieza de campaña a partir del material que manda un cliente (muchos videos, audios de briefing, la web o el portafolio), sin manual de marca. Úsala cuando el usuario mande un montón de videos o audios de un cliente y pida un anuncio, reel o pieza para una campaña, o cuando pida catalogar, organizar o revisar material de un cliente (qué hay en cada video, qué es y qué no es, qué sirve), o cuando pida leer la web del cliente para sacar su marca, o escribir el guion del anuncio. Fase 1: ingesta, transcripción del audio, brief, catálogo de segmentos y búsqueda. Fase 2: marca desde la web, guion con clips sugeridos y locución con Chatterbox (voz autorizada del cliente o de casa). Gratis y local."
---

# Anuncio desde material del cliente (fases 1 y 2)

Convierte el material en bruto de un cliente en cosas reutilizables: un **brief** (qué quiere el cliente, con la fuente de
cada dato), un **catálogo** de segmentos de video (qué se ve, qué no es, qué sirve), una **marca** leída de la web del cliente
un **guion** con clips, una **locución** con voz generada y, en la fase 3, el **montaje** del vídeo final. Va sin manual de marca: todo sale del material, de la web y de lo que pregunta al usuario.

Háblale al usuario en español claro, sin jerga. Antes de cada paso di en una frase qué vas a hacer. Los comandos los lanzas tú.

`{SKILL}` = la carpeta de este `SKILL.md` (`.claude/skills/anuncio-desde-material`). Los scripts están en `{SKILL}/scripts/`.
Procedimiento: fase 1 en `{SKILL}/references/flujo-fase1.md`; fase 2 en `{SKILL}/references/flujo-fase2.md`. Guías:
`catalogo-esquema.md` (segmentos), `marca-esquema.md` (marca), `plantillas-guion.md` (guion).

## Estructura de carpetas

```
Clientes/<cliente>/
  marca/                          (vacío en la fase 1)
  banco/catalogo.json, catalogo.md, hojas/   ← catálogo acumulado y reutilizable entre campañas
  marca/web/<dominio>/ (capturas, paginas.json, texto.md), marca/logos/, marca/marca-inferida.json, marca/tablero-marca.png
  campañas/<campaña>/
    entrada/                      ← material original (no se modifica nunca)
    trabajo/inventario.json, proxies/, transcripciones/, segmentos/
    brief.json, brief-borrador.md, guion.json, guion.md, locucion.txt
    voz/eleccion.json, voz/guion-voz.json, voz/toma-NNN/ (Locucion.wav, Montaje.json, Guion.txt)
```

## Flujo de la fase 1

1. **Ingesta**: `python "{SKILL}/scripts/ingesta.py" --cliente Clientes/<cliente> --campaña <campaña> --desde "<carpeta>"`.
   Trae el material, lo clasifica y crea el inventario y los proxies. Es idempotente.
2. **Transcribir** los audios del cliente: `python "{SKILL}/scripts/brief.py" transcribir --cliente ... --campaña ...`.
   Escribe `brief-borrador.md`.
3. **Brief**: lee `brief-borrador.md` y escribe `brief.json` citando la fuente de cada dato
   (`python "{SKILL}/scripts/brief.py" plantilla ...` si no existe). Valida con `brief.py validar`. Si falta algo obligatorio,
   **pregunta al usuario** lo que indique el validador. No inventes.
4. **Analizar**: `python "{SKILL}/scripts/catalogar.py" analizar --cliente ... --campaña ...`. Corta por escenas, mide la
   calidad, saca el habla de cada tramo y hace las hojas en `banco/hojas/`.
5. **Describir**: abre cada hoja con Read y rellena los campos de `campañas/<campaña>/trabajo/segmentos/<video_id>.json`:
   `es` / `no_es` con precisión, `calidad.nota_visual`, `usable`, `relevancia` frente al brief. Lista pendientes con
   `catalogar.py pendientes`.
6. **Fusionar**: `python "{SKILL}/scripts/catalogar.py" fusionar --cliente ... --campaña ...`. Actualiza el banco y `catalogo.md`.
7. **Resumen al usuario**: qué hay en el material, qué falta para el brief y qué material no sirve (con el motivo).
   Para buscar después: `catalogar.py buscar "<consulta>" --cliente ...`.

## Reglas

- **El original no se toca.** `entrada/` es solo lectura para la skill.
- **No inventar** productos, precios, marcas, teléfonos ni datos de contacto. Si no aparece en el audio, en la pantalla o en el
  encargo, va vacío y se pregunta.
- Si no se puede distinguir algo (por ejemplo, si un calentador es a gas o eléctrico), márcalo como **«incierto»** en `es` o en
  `motivo_no_usable`. Nunca adivines.
- Describe solo lo que se ve en la hoja o se oye en el audio.
- Las rutas con espacios van entre comillas en la terminal.
- Todo corre en CPU. La transcripción usa Whisper turbo en int8 (`--modelo` para cambiarlo). Las transcripciones y los
  segmentos ya hechos no se repiten.

## Fase 2 (marca y guion)

Tras el brief y el catálogo. Detalle en `{SKILL}/references/flujo-fase2.md`.

1. **Marca desde la web**: `python "{SKILL}/scripts/marca.py" leer --cliente Clientes/<cliente> --url <web>` (lee la home y
   hasta 6 páginas internas). Abre `marca/web/<dominio>/texto.md` y la captura con Read.
2. `marca.py proponer --cliente ... [--dominio ...]` crea `marca/marca-inferida.json`. Completa tú `sector`, `tono` y los
   servicios reales; pregunta lo que la web no diga. No inventes.
3. `marca.py muestra --cliente ...` genera `marca/tablero-marca.png`. Revísalo con Read, enséñaselo al usuario y, con su
   visto bueno, pon `"confirmado": true`. `marca.py validar --cliente ...` comprueba lo obligatorio (sale con 1 si falta algo).
4. **Guion**: `guion.py plantilla --cliente ... --campaña ... --estructura anuncio-15|anuncio-30|anuncio-60|reel`. Escribe
   tú la `locucion` y las `texto_pantalla` de cada bloque con brief, marca y catálogo.
5. `guion.py sugerir-clips --cliente ... --campaña ...` propone clips por bloque. Tú eliges los `clips`.
6. `guion.py validar --cliente ... --campaña ...` (duraciones, cartelas, CTA, clips, lo que no debe aparecer). Corrige
   los errores. Después `guion.py texto --cliente ... --campaña ...` exporta `guion.md` y `locucion.txt`.
7. **Voz** (detalle en `flujo-fase2.md`, sección C): `voz.py elegir --cliente ... --campaña ...`, prueba de un bloque con
   `voz.py locutar --prueba-bloque N`, `voz.py locutar --con-asr` y `guion.py validar` con los tiempos reales.
   Solo voces con permiso: primero la del cliente, luego el banco de casa (`references/voz-por-sector.md`). Si no hay
   ninguna adecuada, no genera nada y explica cómo dar de alta una. Es voz generada: no se atribuye a nadie ni se presenta
   como grabación real.

Reglas de la fase 2: lo que no esté en la web, el material o el encargo se pregunta, nunca se inventa. El logo se usa tal
cual. La marca confirmada no se pisa al volver a proponer.

## Fase 3 (montaje)

Detalle en `{SKILL}/references/flujo-fase3.md`; contrato de la pieza en `references/pieza-esquema.md`.

1. `python "{SKILL}/scripts/componer.py" planear --cliente ... --campaña ... --formatos 9:16,16:9 --musica auto` → `montaje/<f>/pieza.json`.
   Revisa la pieza (duraciones, clips repetidos, música) antes de seguir.
2. `render --formato 9:16 --borrador` → `verificar --formato 9:16 --borrador` → Claude revisa `montaje/<f>/revision.jpg` con Read.
3. `render --formato 9:16` y `--formato 16:9` → `verificar` (sale con 1 si algo falla).

Los clips salen de los originales de `entrada/`, nunca del proxy. Si falta `scripts/motion.py`, el montaje usa sustitutos y lo avisa.
Las tipografías se descargan con `motion.py fuentes` (una vez por marca).
