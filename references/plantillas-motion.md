# Plantillas de motion graphics

Catálogo de `plantillas/*.html`. Las dibuja `scripts/motion.py` con los colores y tipografías de `marca`: `muestra` (fotograma fijo para revisar) y `base` / `superior` (vídeo para la pieza). Todas se adaptan a 9:16, 1:1, 4:5 y 16:9, respetan la zona segura y se ajustan solas: si una línea no cabe, baja el cuerpo; nunca se desbordan.

Todas las animaciones dependen solo de `t` (segundos desde el inicio del elemento): el mismo `t` da siempre el mismo fotograma. Sin red, sin aleatoriedad. Al final de cada elemento sale una fundición de 0,25 s.

## Tabla

| Plantilla | Capa | Datos | Duración recomendada | Rol del guion |
|---|---|---|---|---|
| `titulos-escalonados` | base | `lineas[]` (2–4), `destacar[]` (índices en acento con fondo que crece), `fondo`: `primario` \| `fondo` \| `degradado` | 2,5–3,5 s | gancho, problema |
| `palabra-clave` | base | `antes`, `palabra`, `despues`, `fondo`: `fondo` \| `primario` | 2–3 s | gancho, beneficio |
| `lista-check` | base | `titulo`, `items[]` (2–4) | 3–4 s | beneficios, qué incluye |
| `cifra-oferta` | base | `valor` («$150.000»), `etiqueta`, `nota` | 2,5–3 s | oferta, precio |
| `cta-final` | base | `titulo`, `subtitulo`, `boton`; de `marca.contacto`: `whatsapp`, `telefono`, `web` y el logo | 3–4 s | cierre (siempre el último) |
| `cartela-inferior` | superior | `titulo`, `subtitulo`, `y` (opcional, posición vertical) | 2–3 s | texto sobre un clip |
| `transicion-barrido` | uso interno de `transicion_entrada: barrido` | `color` (por defecto el primario) | 0,35–0,5 s | entre dos clips |
| `superior` | capa transparente (la compone `motion.py superior`) | cartelas, logo y subtítulos de palabra activa | toda la pieza | — |

## Detalles por plantilla

- **titulos-escalonados**: cada línea entra con desfase de 0,16 s (deslizamiento y opacidad, expo-out). Las líneas de `destacar` llevan un fondo de acento que crece detrás del texto.
- **palabra-clave**: la palabra va en una caja de acento que crece; «antes» y «despues» (si existen) entran a su tiempo.
- **lista-check**: cada check se dibuja (trazo) y luego entra su texto. El icono usa el acento si se ve sobre el fondo; si no, el secundario.
- **cifra-oferta**: la cifra entra con una ligera escala y una regla debajo se extiende; la etiqueta y la nota llegan después.
- **cta-final** (correcciones de calidad): jerarquía logo → título (texto de pantalla del CTA) → contacto principal en una píldora grande con su icono (WhatsApp si existe; si no, el teléfono; si no, la web) → botón (solo si su texto es distinto del título) → vías secundarias pequeñas (web, y teléfono si es distinto del WhatsApp). Los datos de contacto se comparan por dígitos y no se repiten. El bloque ocupa ~60 % de la zona segura (se ajusta a cada formato) y entra escalonado. Los iconos son SVG en línea.
- **cartela-inferior**: franja de acento a la izquierda y bloque del primario. Entra desde la izquierda. En `superior` se usa la misma función (`PZ.cartela`).
- **transicion-barrido**: la franja de color entra por la izquierda en la primera mitad y sale por la derecha en la segunda. **Nota:** `planear` ya no la usa; el barrido al `cta` lo dibuja la capa `superior` (ver pieza-esquema.md).
- **superior**: cartelas en su tramo; logo en la esquina de `datos.posicion` (`arriba-izquierda`, `arriba-derecha`, `abajo-izquierda`, `abajo-derecha`) con `datos.opacidad`; subtítulos en grupos de hasta `max_palabras`, en caja semitransparente, por encima de la zona segura inferior, con la palabra que suena en color acento.

## Reglas de color y tipografía

- **Contraste**: el texto debe llegar a 4,5:1 sobre su fondo. Si no, la plantilla prueba otros textos (el de marca, blanco, negro) y, si hace falta, otro color de la paleta para el fondo, y avisa. No cambia nada en silencio sin aviso.
- **Degradado**: solo se usa si hay un color de texto con 4,5:1 en el inicio, el medio y el fin del degradado. Si no, se usa color plano y se avisa.
- **Subtítulos**: texto grande en negrita, así que basta 3:1 para el acento sobre la caja oscura. Si ni el acento ni el primario llegan, la palabra activa va en blanco y se avisa.
- **Fuentes**: se incrustan en base64 desde `archivo`. Si falta, se usa sans-serif del sistema y se avisa. `motion.py fuentes --cliente DIR` las baja de Google Fonts.
- **Logo**: se usa tal cual (sin recolorear). Si el logo es claro sobre un fondo claro, no se corrige: es decisión del usuario.
