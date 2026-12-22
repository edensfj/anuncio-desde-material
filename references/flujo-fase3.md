# Flujo de la fase 3 (montaje)

Entrada: guion.json con `voz` por bloque, voz/toma-NNN (Locucion.wav, Montaje.json y, si existe, Locucion.json), banco/catalogo.json
con clips `usable: true` en los bloques «clip», marca/marca-inferida.json y, si la hay, marca/logos y marca/fuentes.
Salida: campañas/<C>/final/<C>-<formato>.mp4. Contrato de la pieza: `pieza-esquema.md`.

Comandos (de `scripts/`, con `--cliente` y `--campaña`; las rutas con espacios van entre comillas):

1. **Planear**: `componer.py planear --formatos 9:16,16:9 --musica auto --subtitulos si --transicion fundido`.
   Genera `montaje/<f>/pieza.json` por formato. Imprime por bloque qué elemento sale, el encuadre de cada clip y el motivo.
2. **Revisar pieza.json**: duraciones por bloque, clips repetidos (avisos), música (lofi por defecto si el tono no está definido)
   y que no falte ninguna cartela o CTA. Si algo no cuadra, corrige el guion o los clips y vuelve a planear.
3. **Borrador**: `componer.py render --formato 9:16 --borrador` (mitad de resolución, CRF 23, `montaje/<f>/borrador.mp4`).
4. **Verificar** el borrador (ffprobe, sonoridad y hoja de revisión): `componer.py verificar --formato 9:16 --borrador`.
   La hoja `montaje/<f>/revision.jpg` se revisa con Read.
5. **Render final**: `componer.py render --formato 9:16` y `--formato 16:9`. Intermedios en `montaje/<f>/partes/` (con caché por hash).
6. **Verificar final**: `componer.py verificar --cliente ... --campaña ...`. Sale con 1 si algo falla.

Controles de `verificar`: tamaño, fps 30, duración frente a la pieza (±0,1 s), H.264 High, yuv420p, AAC 48 kHz,
`+faststart`, LUFS integrado entre −15 y −13, pico verdadero ≤ −1 dBTP, negros de más de 0,5 s y congelados no previstos
(los de bloques de texto son esperados). Avisos: no fallan la verificación.

Decisiones técnicas que conviene conocer:
- Las transiciones solapan el final del elemento anterior: cada parte se renderiza con su cola (`transicion_entrada.duracion`),
  y el encadenado recalcula los desplazamientos para que la duración total sea exacta.
- `barrido` es una franja de 0,53 s de la capa superior, centrada en el corte al `cta` (no añade duración; antes era un elemento de la base de 0,37 s).
- La mezcla de audio la hace ffmpeg en una pasada aparte: voz por bloques, música con sidechain (ducking aproximado) y
  `loudnorm` en dos pasadas antes de codificar el vídeo.
- Sin `motion.py`, el compositor usa sustitutos y lo avisa (color sólido con texto; capa transparente).
- `mix.py` de editar-reels-codex no se usa: exige `words.json` y el pipeline de ese kit (sfx, perfiles).
