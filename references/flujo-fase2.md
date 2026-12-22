# Flujo de la fase 2 (marca desde la web y guion), paso a paso

Requisito: la fase 1 hecha (brief validado y banco fusionado). `{SKILL}` es la carpeta de la skill. Cliente de ejemplo
`Clientes/acme`, campaña `demo`. Los comandos se lanzan con el Python del kit (los scripts se reenvían solos).

## A. Marca desde la web

1. **Leer la web.** Pregunta al usuario las URLs si no las ha dado.
   ```
   python "{SKILL}/scripts/marca.py" leer --cliente Clientes/acme --url https://www.ejemplo.com --max-paginas 6
   ```
   Lee la home y hasta 6 páginas internas del mismo dominio. Si el navegador del kit no abre, usa `--canal chrome`.
2. **Leer lo extraído.** Abre con Read `marca/web/<dominio>/texto.md` y mira al menos la captura de escritorio de la
   home (`capturas/p01-escritorio.png`). Anota qué servicios ofrece y a quién, y qué sector parece.
3. **Proponer el borrador.** Si se leyeron varias webs, añade `--dominio`.
   ```
   python "{SKILL}/scripts/marca.py" proponer --cliente Clientes/acme --dominio ejemplo.com
   ```
4. **Completar lo que la web no dice.** Edita `marca/marca-inferida.json`:
   - `sector`: del texto de la web. Si no está claro, pregunta al usuario. No lo inventes.
   - `tono`: pregunta al usuario, o deduce de la web solo si es evidente y lo dices.
   - `servicios`: quita lo que no es servicio (menú, idioma, legal) y deja los reales.
   - Revisa `avisos` y resuélvelos con el usuario (teléfonos distintos, nombre tomado del título, contraste).
5. **Tablero.** Genera la imagen y mírala con Read:
   ```
   python "{SKILL}/scripts/marca.py" muestra --cliente Clientes/acme
   ```
   Enseña `marca/tablero-marca.png` al usuario y pide confirmación de colores, tipografías, logo y contacto.
6. **Confirmar.** Cuando el usuario apruebe, pon `"confirmado": true` en `marca-inferida.json`. Si pide cambios, edita
   el JSON a mano (los campos editados no se pisan al volver a proponer, salvo con `--forzar`, que nunca toca una marca
   confirmada).
7. **Validar.**
   ```
   python "{SKILL}/scripts/marca.py" validar --cliente Clientes/acme
   ```
   Sale con código 1 si faltan el nombre, el color principal, la tipografía de títulos o una vía de contacto. Pregunta al
   usuario cada campo que liste.

## B. Guion

8. **Plantilla.** Elige la estructura según el formato y la duración del brief (`anuncio-15`, `anuncio-30`,
   `anuncio-60` o `reel`; ver `references/plantillas-guion.md`).
   ```
   python "{SKILL}/scripts/guion.py" plantilla --cliente Clientes/acme --campaña demo --estructura anuncio-30
   ```
   Crea `campañas/demo/guion.json`. No la pisa si ya existe (con `--forzar` sí).
9. **Escribir.** Con el brief, la marca confirmada y el catálogo delante, escribe en `guion.json`:
   - `locucion` de cada bloque, dentro de `palabras_max`.
   - `texto_pantalla` (cartelas, máximo 7 palabras cada una).
   - En el `cta`, el dato de contacto exacto del brief o de la marca.
   No inventes precios, plazos ni cifras que no estén en las fuentes.
10. **Buscar clips.**
    ```
    python "{SKILL}/scripts/guion.py" sugerir-clips --cliente Clientes/acme --campaña demo
    ```
    Escribe `clips_sugeridos` por bloque. Abre las hojas de los candidatos con Read si hace falta.
11. **Elegir clips.** Pon en `clips` los ids que usa cada bloque de tipo `clip`, en orden, sumando al menos su duración.
    Descarta los que el brief no permite (`no_debe_aparecer`).
12. **Validar el guion.**
    ```
    python "{SKILL}/scripts/guion.py" validar --cliente Clientes/acme --campaña demo
    ```
    Corrige cada error y revisa los avisos. Si cambias la locución, vuelve a `sugerir-clips` si los clips ya no encajan.
13. **Exportar.**
    ```
    python "{SKILL}/scripts/guion.py" texto --cliente Clientes/acme --campaña demo
    ```
    Genera `campañas/demo/guion.md` (tabla para leer) y `campañas/demo/locucion.txt` (solo la locución, un bloque por
    línea; los bloques sin locución no aparecen).

## C. Voz (Chatterbox, local)

Requisitos: guion validado (paso 12) y el entorno de voz del proyecto (`VOCES_HOME`, por defecto
`dependencias/voces`; la skill `clonar-voz` debe estar en `.claude/skills/`). Exporta `VOCES_HOME` y `REELS_CODEX_KIT`
en cada comando. Chatterbox corre en CPU y tarda minutos: lanza `locutar` en segundo plano y espera a que termine.

Política: primero una voz autorizada **del cliente** (`banco/<slug>/...`, el slug sale de `marca-inferida.json` o del nombre
de la carpeta); si no la hay, una voz del **banco de casa** (`banco/casa/...`) elegida por sector y tono
(`references/voz-por-sector.md`). Si no hay ninguna adecuada, no se genera nada: `elegir` imprime cómo dar de alta una
y sale con código 1. Nunca se usa una voz sin permiso ni la de alguien que solo sale en un video del cliente.

14. **Elegir la voz.**
    ```
    python "{SKILL}/scripts/voz.py" elegir --cliente Clientes/acme --campaña demo
    ```
    Escribe `campañas/demo/voz/eleccion.json` (marca, voz, registro, motivo, alternativas) y el campo `voz` de
    `marca/marca-inferida.json`. Si la marca está confirmada, no la toca y avisa. Con `--voz MARCA/VOZ/REGISTRO` se
    fuerza una voz concreta (debe existir y tener permiso). Las voces con `prueba: true` solo se usan así.
    Para ver el banco: `voz.py listar --cliente Clientes/acme`.
15. **Prueba de un bloque** (recomendado antes de todo el guion). Valida el registro y el timbre con poco coste:
    ```
    python "{SKILL}/scripts/voz.py" locutar --cliente Clientes/acme --campaña demo --prueba-bloque 1
    ```
    Sintetiza solo ese bloque en `campañas/demo/voz/toma-NNN/` y no toca `guion.json`.
16. **Locutar el guion completo.**
    ```
    python "{SKILL}/scripts/voz.py" locutar --cliente Clientes/acme --campaña demo --con-asr
    ```
    Trocea cada locución (máximo 295 caracteres por trozo; una frase larga se parte por frases), expande cifras, teléfonos y
    siglas solo para hablar (el texto de pantalla no cambia), sintetiza en `campañas/demo/voz/toma-NNN/` (nunca sobrescribe
    una toma) y, con `--con-asr`, transcribe para cotejarla con el guion. Deja en la toma `Locucion.wav`, `Montaje.json`,
    `Guion.txt`, `mapa.json` (qué trozo es de qué bloque) y `Locucion.json`/`.srt`. Luego escribe en cada bloque de
    `guion.json` `voz: {inicio, fin, duracion_real}` con los tiempos reales y muestra la tabla objetivo frente a real.
17. **Validar con tiempos reales.**
    ```
    python "{SKILL}/scripts/guion.py" validar --cliente Clientes/acme --campaña demo
    ```
    Si hay `voz.duracion_real`, valida con ellos. Un bloque sin locución cuenta su duración objetivo. Si un bloque supera
    su objetivo en más de un 15 % o la pieza se aleja más de un 10 % del total, es un error: ajusta la locución y repite
    el paso 16.

Regla: es voz generada. No se atribuye a nadie ni se presenta como grabación real; el permiso queda en el perfil de la voz.

## Qué no hace esta fase

- No monta el video ni las cartelas animadas (eso va con las skills de edición).
- No descarga fuentes: las tipografías se nombran y se sugiere una libre parecida.
- No llena formularios ni inicia sesión en webs de clientes.
