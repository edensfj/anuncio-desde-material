# Marca desde la web: esquema y reglas

La marca no sale de un manual: sale de la web del cliente (leída con `marca.py leer`) y de lo que confirma el usuario.
Todo queda en `Clientes/<cliente>/marca/`:

```
marca/
  web/<dominio>/capturas/p01-escritorio.png, p01-movil.png …   ← capturas (1440 y 390 px, hasta 4000 px de alto)
  web/<dominio>/paginas.json    ← datos crudos de cada página (títulos, texto, enlaces, colores, fuentes, contacto, JSON-LD)
  web/<dominio>/texto.md        ← el texto legible de la web para que Claude lo lea
  logos/                        ← logos descargados, con nombre y origen (no se redibujan)
  marca-inferida.json           ← borrador de la marca (lo rellena proponer y completan Claude y el usuario)
  tablero-marca.png             ← tablero visual para revisar con Read y confirmar con el usuario
```

## marca-inferida.json

| Campo | Tipo | Quién lo pone | Qué significa |
|---|---|---|---|
| `version` | número | proponer | 1 |
| `nombre` | texto | proponer (Claude confirma) | nombre comercial. Sale de `og:site_name`, del JSON-LD o del título de la home (en ese caso hay aviso) |
| `dominio` | texto | proponer | dominio sin `www.` |
| `sector` | texto o `null` | **Claude / usuario** | sector del negocio. Si la web no lo dice, `null` y se pregunta |
| `servicios` | lista | proponer (Claude depura) | candidatos desde el menú y los `h2`. Pueden tener ruido: Claude elimina lo que no es servicio |
| `paleta` | objeto | proponer | `primario` (botones de llamada a la acción), `secundario` (cabecera), `acento` (enlaces), `fondo`, `texto`. Hex |
| `paleta_dominante` | lista | proponer | colores dominantes de las capturas (k-means), con porcentaje. Solo referencia |
| `tipografias` | objeto | proponer | `titulos` y `cuerpo` (familia tal como la usa la web), `libre` (si es libre) y `equivalente_libre` (propuesta libre parecida) |
| `logo` | objeto o `null` | proponer | `archivo` elegido, `origen` (header-svg, header-img, apple-touch-icon, favicon, og:image), `url` y `variantes` |
| `contacto` | objeto | proponer | `telefono`, `whatsapp`, `email`, `web`, `direccion`, `redes[]`. Lo que aparece en la web |
| `tono` | texto o `null` | **Claude / usuario** | cercano, serio, divertido… Si no está, se pregunta |
| `voz` | objeto o `null` | `voz.py elegir` | `{marca, voz, registro}` de la voz elegida. No se toca si la marca está `confirmado` |
| `fuentes` | lista | proponer | `{dato, url}`: de qué página sale cada dato |
| `avisos` | lista | proponer | lo que hay que revisar (contraste, teléfonos distintos, nombre tomado del título…) |
| `confirmado` | sí/no | **usuario** | `true` solo cuando el usuario ha visto el tablero y lo ha aprobado |

## Reglas

- **No inventar.** Si la web no muestra algo (teléfono, sector, tono), va en `null` y se pregunta. Nunca se completa a partir
  de suposiciones sobre el sector.
- **El logo se respeta.** Se usa el archivo tal cual; no se redibuja ni se recolorea.
- **Contraste.** Texto sobre fondo y botón principal deben llegar a 4,5:1 (WCAG AA). Si no, aparece un aviso y se
  decide con el usuario; no se cambia el color en silencio.
- **Fusión, no sobrescritura.** `proponer` rellena solo los campos vacíos. Con `--forzar` rehace lo automático, pero nunca
  pisa nada de una marca con `confirmado: true`. `sector`, `tono` y `voz` no los toca nunca.
- **Varias webs.** Si se leyeron varios dominios, `proponer` exige `--dominio`; no mezcla datos de dos marcas.
- **Fuentes.** Las tipografías se nombran, no se descargan. Si la original no es libre, `equivalente_libre` propone una
  Google Font parecida; el usuario la aprueba o no.
- **Solo lectura pública.** `marca_web.cjs` no rellena formularios, no hace login y no sigue enlaces de otros dominios.
  Cierra banners de cookies solo si el botón es de «rechazar».
