# anuncio-desde-material

Skill de Claude Code que convierte el material en bruto que manda un cliente (videos, audios de WhatsApp con el encargo y la web o el portafolio) en un anuncio o un reel listo para publicar. No necesita manual de marca.

1. **Ingesta**: inventario, duplicados y proxies. Los originales no se tocan.
2. **Brief**: transcribe los audios del cliente y extrae qué pide, citando la fuente de cada dato.
3. **Catálogo**: corta los videos por escenas, mide su calidad y describe cada segmento: qué es, qué **no** es y para qué sirve. El banco se reutiliza entre campañas.
4. **Marca desde la web**: logo, paleta, tipografías, contacto, servicios y tono, con un tablero que el usuario confirma.
5. **Guion**: estructuras de 15, 30 y 60 s y de reel, con clips sugeridos del catálogo y un validador.
6. **Voz**: locución con Chatterbox. Usa primero la voz autorizada del cliente; si no hay, una del banco de casa elegida por sector.
7. **Montaje**: títulos animados, cartelas, transiciones, subtítulos sincronizados, música con *ducking*, máster a −14 LUFS y exportación en 9:16, 1:1, 4:5 y 16:9. Termina con un control de calidad.

Todo corre en local y en CPU.

## Instalación

Para todos tus proyectos (`~/.claude/skills`):

```bash
git clone https://github.com/edensfj/anuncio-desde-material.git ~/.claude/skills/anuncio-desde-material
```

Para un solo proyecto:

```bash
git clone https://github.com/edensfj/anuncio-desde-material.git "<proyecto>/.claude/skills/anuncio-desde-material"
```

Otra opción es el instalador, que además comprueba las dependencias (sin `--proyecto` instala en `~/.claude/skills`):

```bash
curl -fsSL https://raw.githubusercontent.com/edensfj/anuncio-desde-material/main/instalar.sh | bash -s -- --proyecto "<proyecto>"
```

Para actualizar, ejecuta `git -C <carpeta-de-la-skill> pull` o vuelve a lanzar el instalador. Después abre una sesión nueva de Claude Code y la skill aparece como `/anuncio-desde-material`.

## Dependencias (no van en este repositorio)

| Qué | Para qué | Cómo se configura |
|---|---|---|
| Kit de edición `reels-codex` (Python con faster-whisper, numpy y PIL, Node con Playwright y Chromium, modelo Whisper large-v3-turbo) | Transcripción, análisis, render de motion y navegador | Lo instala `editar-reels-codex/scripts/instalar.py`. Ruta en `REELS_CODEX_KIT` (por defecto `~/.reels-codex`) |
| Skill `editar-reels-codex` | Música original (`musica.cjs`) | Instalada junto a esta, en la misma carpeta `skills/` |
| Skill `clonar-voz` y su entorno de voces (Chatterbox y Qwen) | Locución | Ruta en `VOCES_HOME`, más el banco de voces autorizadas |
| FFmpeg 6 o superior (con xfade, libass, loudnorm y sidechaincompress), Python 3.10 o superior y Node 18 o superior | Todo | Gestor de paquetes del sistema |

Esas skills y el kit tienen sus propias licencias (las de Viegas Estudio no permiten redistribuirlas), así que se instalan desde su paquete original y **no** se incluyen aquí.

Si los instalas dentro del proyecto, define las rutas en `<proyecto>/.claude/settings.json`:

```json
{ "env": { "REELS_CODEX_KIT": "/ruta/al/kit", "VOCES_HOME": "/ruta/a/voces" } }
```

## Uso

En Claude Code, dentro del proyecto donde quieras trabajar con los clientes:

> Te paso el material del cliente en `material-entrante/`, su web es https://… y quiere dos reels de 30 s.

La skill trabaja en `Clientes/<cliente>/` (marca, banco y campañas). Los detalles están en `SKILL.md` y en `references/`.

## Reglas que respeta

- Los originales del cliente no se modifican.
- No inventa marcas, precios ni contactos: lo que falta se pregunta.
- Solo usa voces con permiso registrado. Es voz generada y no se atribuye a nadie.
- El logo se usa tal cual, sin recolorearlo.
