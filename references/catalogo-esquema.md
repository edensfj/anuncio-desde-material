# Esquema del segmento (catálogo)

Cada video se corta en segmentos. Un segmento es la unidad que se reutiliza en campañas. Se guarda en dos sitios:

- `campañas/<campaña>/trabajo/segmentos/<video_id>.json` — lo que sale de `analizar`, con los campos que rellena Claude.
- `banco/catalogo.json` — lo descrito y fusionado con `fusionar`, reutilizable entre campañas.

## Campos

| Campo | Tipo | Quién lo pone | Qué significa |
|---|---|---|---|
| `id` | texto | analizar | `<video_id>-sNN`, estable mientras no cambien los tiempos |
| `video_id` | texto | analizar | id del video en el inventario (10 caracteres) |
| `archivo` | texto | analizar | nombre del archivo original |
| `ruta` | texto | analizar | ruta relativa a `entrada/` |
| `campaña_origen` | texto | analizar | campaña en la que se analizó |
| `inicio`, `fin`, `duracion` | segundos | analizar | tramo dentro del video |
| `orientacion` | vertical / horizontal / cuadrado | analizar | heredada del video |
| `descripcion` | 1–2 frases | **Claude** | qué se ve de verdad. Vacío = pendiente |
| `objetos` | lista | **Claude** | cosas visibles concretas («calentador de paso», «llave de gas») |
| `acciones` | lista | **Claude** | qué hace alguien o qué pasa («se enciende el piloto») |
| `lugar` | texto | **Claude** | sitio visible («cocina», «exterior», «estudio blanco») o `null` |
| `personas` | objeto | **Claude** | `cantidad`, `rol` (técnico, cliente…), `a_camara` (sí/no) |
| `texto_en_pantalla` | texto | **Claude** | rótulos o textos legibles en el fotograma, o `null` |
| `habla` | texto | analizar | lo que se oye en el tramo (de Whisper). No se edita |
| `es` | lista | **Claude** | identificación positiva concreta («calentador de agua a gas de paso, marca X») |
| `no_es` | lista | **Claude** | confusiones a evitar («NO es calentador eléctrico de tanque») |
| `plano` | general / medio / detalle / cenital | **Claude** | tipo de plano |
| `movimiento_camara` | texto | **Claude** | fija, paneo, travelling, a mano… |
| `calidad` | objeto | analizar (+ `nota_visual` de Claude) | métricas y `puntuacion_tecnica` 0–1 |
| `usable` | sí / no / `null` | **Claude** | ¿sirve para la campaña tal como está? |
| `motivo_no_usable` | texto | **Claude** | por qué no sirve (desenfocado, oscuro, no es el producto…) |
| `mejor_momento` | segundos | **Claude** | instante más claro dentro del tramo |
| `etiquetas` | lista | **Claude** | palabras clave para buscar («mantenimiento», «exterior», «invierno») |
| `relevancia` | objeto por campaña | **Claude** | `{ "<campaña>": { "puntuacion": 0–1, "motivo": "…" } }` frente al brief |
| `miniatura` | ruta | analizar | fotograma del 50 % del tramo |
| `hoja`, `fila` | ruta, número | analizar | hoja de fotogramas donde está el tramo y su fila |

### Métricas de `calidad`

- `nitidez` (0–1): varianza del laplaciano en escala logarítmica. Más alto = más detalle y menos desenfoque.
- `exposicion` (0–1): luma media cerca de 127 y poco recorte (sombras o luces quemadas).
- `estabilidad` (0–1): inversa de la diferencia media entre fotogramas consecutivos. Ojo: mide cualquier movimiento
  (también el del sujeto), no solo el temblor de cámara.
- `saturacion` (0–1): cercanía a una saturación media de 0,4.
- `puntuacion_tecnica` (0–1): media ponderada (nitidez 0,35; exposición 0,30; estabilidad 0,25; saturación 0,10).
  Si falta una métrica, se reparte el peso entre las demás.
- `medidas`: valores sin normalizar (laplaciano, luma, % recortado, diferencia entre fotogramas, saturación).

## Cómo describir con precisión

- Describe solo lo que se ve en la hoja o lo que dice el audio. Si no se ve con claridad, escribe «incierto».
- Nombra el objeto con su función concreta («calentador de agua a gas de paso»), no con un genérico («aparato»).
- Si dos cosas se parecen y se confunden, ponlo en `no_es` («NO es calentador eléctrico de tanque»).
- No inventes marca, modelo, precio, teléfono ni dato de contacto que no aparezca en pantalla o en el audio.
- Si no se puede distinguir (p. ej. si el calentador es a gas o eléctrico), marca «incierto» en `es` y escribe el motivo en
  `motivo_no_usable` o en la descripción. Nunca adivines.
- `usable: false` cuando el tramo esté desenfocado, muy oscuro, cortado por una persona que pasa, o no muestre el producto.
- `relevancia.puntuacion` mide lo útil que es para el brief de esa campaña, no la calidad técnica.
