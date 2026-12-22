# Plantillas de guion: estructuras, reglas y cartelas

Las estructuras (bloques, duraciones y roles) están en `references/estructuras-guion.json`. Lo usa `guion.py plantilla`.
Esta página explica cómo escribir cada bloque.

## Estructuras

| Estructura | Duración | Bloques (duración en segundos) |
|---|---|---|
| `anuncio-15` | 15 s | gancho 3 · solucion 7 · cta 5 |
| `anuncio-30` | 30 s | gancho 4 · problema 5 · solucion 8 · demostracion 7 · cta 6 |
| `anuncio-60` | 60 s | gancho 5 · problema 8 · solucion 10 · demostracion 15 · prueba_social 10 · oferta 6 · cta 6 |
| `reel` | 30 s (rango 15–45 s) | gancho 3 · problema 4 · demostracion 12 · solucion 6 · cta 5 |

Si el brief pide otra duración, `plantilla` escala los bloques a esa duración (pasos de medio segundo) y avisa si se aleja
más de un 30 % de la estructura.

## Roles

| Rol | Visual | Para qué |
|---|---|---|
| `gancho` | motion | Primeros 2 s. Pregunta o dolor concreto. Cartelas que entran una tras otra |
| `problema` | motion | El problema del público, con sus palabras |
| `solucion` | clip | Qué ofrece la marca para ese problema (producto o servicio exacto del brief) |
| `demostracion` | clip | El producto o servicio en acción, con clips del banco |
| `prueba_social` | imagen | Cifra, reseña o caso real. Solo si está en el material o en la web |
| `oferta` | motion | Precio o promoción tal como está en el brief. Sin oferta, no se usa |
| `cta` | cta | Pantalla final de contacto con el dato del brief o de la marca |

## Reglas de escritura

- **Velocidad.** Español locutado: unas 2,5 palabras por segundo. `palabras_max` de cada bloque sale de ahí.
- **Tolerancia.** La locución de cada bloque no puede pasar de su duración +15 %. La duración de la pieza es la suma de
  cada bloque (su locución, o su objetivo si no tiene locución o es un bloque visual, lo que sea mayor) y debe quedar
  dentro de ±10 % de la duración objetivo. Si el bloque ya tiene la voz generada, `validar` usa su tiempo real.
- **Gancho.** Los primeros 2 s dicen algo que el público reconoce: una pregunta o un dolor concreto. Ejemplo:
  «¿Tu calentador de agua no enciende?». Nada de presentar la empresa antes del gancho.
- **Cartelas.** Máximo 7 palabras (aviso a partir de 8; error a partir de 13). Cada cartela es una idea. En el gancho
  entran una tras otra.
- **Cierre.** El bloque `cta` repite el dato de contacto del brief (teléfono, WhatsApp o web). `validar` comprueba que
  el dígito del teléfono aparece en el CTA.
- **Solo lo que existe.** No se prometen precios, plazos, certificaciones ni cifras que no estén en el brief, la web o el
  material. Si falta, se pregunta.
- **Lo que no debe aparecer.** Si el brief tiene `no_debe_aparecer`, ni el texto ni los clips elegidos pueden mostrarlo.

## Clips

`sugerir-clips` propone candidatos del banco para cada bloque con la misma búsqueda que `catalogar.py buscar`
(penalización por «NO es» incluida). Claude elige los clips mirando las hojas y los pone en `clips`. Un bloque de clip
necesita clips que sumen al menos su duración. Los segmentos marcados como no usables no se proponen.
