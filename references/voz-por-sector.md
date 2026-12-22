# Voz por sector: sugerencias para elegir la voz de casa

Esta tabla es una **sugerencia** que el usuario puede cambiar. No sustituye la voz autorizada del cliente, que siempre
tiene prioridad (ver `scripts/voz.py elegir`). Sirve para escoger una voz del banco de casa cuando el cliente no tiene
ninguna.

`voz.py elegir` toma el sector de `marca/marca-inferida.json` y el público de `brief.json`. Busca las palabras clave
de cada fila (sin tildes, al inicio de palabra), elige la fila con más coincidencias (las del sector pesan el doble)
y aplica después los ajustes por tono y por público.

| Sector o tipo de marca | Género | Edad | Energía | Timbre | Ritmo | Registro | Por qué |
|---|---|---|---|---|---|---|---|
| Maquinaria, construcción e industria | hombre | adulta | firme | grave | medio | firme | Transmite solidez y experiencia técnica al público que compra equipos y servicios de obra. |
| Moda, belleza y bienestar | mujer | adulta joven | cálida | medio | medio | cálido | Es el público habitual de estos sectores y la voz suele leerse como cercana y cuidada. |
| Tecnología y software | cualquiera | adulta | clara | neutro | medio | neutro | El producto manda: una voz limpia y sin marcar género evita sesgar la marca. |
| Salud, clínicas y veterinaria | cualquiera | adulta | calmada | medio | lento | neutro | La tranquilidad es lo que busca el público; el género lo elige el cliente. |
| Hogar y servicios técnicos (calentadores, fontanería, climatización, electricidad, reformas) | hombre | adulta | firme y cercana | medio-grave | medio | firme | Son servicios de técnico a domicilio: se asocian a una voz de oficio que da confianza. |
| Alimentación y restauración | cualquiera | adulta | cálida | medio | medio | cálido | Apetito y cercanía; el tono cálido pesa más que el género. |
| Educación y formación | mujer | adulta | clara y amable | medio | medio-lento | neutro | Explica con claridad; suele funcionar bien una voz paciente. |
| Inmobiliaria | cualquiera | adulta | firme y cercana | medio | medio | firme | Hay que dar seguridad al comprar o alquilar; el género es indiferente. |
| Sin sector claro (defecto) | cualquiera | adulta | neutra | medio | medio | neutro | Último recurso. Pregunta el sector antes de generar. |

## Ajustes

Los ajustes modifican energía, registro y ritmo de la fila elegida. No cambian el género.

- **Tono de la marca** (`marca-inferida.json`, campo `tono`):
  - serio, formal, profesional o técnico → energía sobria, registro firme.
  - cercano, amable, cálido o familiar → energía cálida, registro cálido.
  - enérgico, dinámico, divertido o jovial → energía enérgica, registro enérgico, ritmo rápido.
  - premium, lujo, exclusivo o elegante → energía pausada, registro neutro.
- **Público del brief** (`brief.json`, campo `publico`):
  - jóvenes, adolescentes, Gen Z o millennials → energía enérgica.
  - empresas, profesionales, B2B o industria → energía firme.
  - personas mayores o tercera edad → ritmo lento, energía clara.
  - familias, madres o padres → energía cálida.

Los valores exactos de la tabla JSON de abajo son los que usa el script. Si el banco usa otros nombres de registro,
`elegir` no los encuentra y la coincidencia de registro no suma; el resto sigue funcionando.

## Reglas de uso

- **Prioridad.** 1) Voz autorizada del cliente con permiso activo. 2) Voz de casa que cumpla el género de la fila
  (si la fila lo fija) y tenga etiquetas. 3) Si no hay ninguna, no se genera nada y se imprimen las instrucciones de alta.
- **Voces de prueba.** Las voces con `prueba: true` en sus etiquetas nunca se eligen solas; solo con `--voz`.
- **Permiso.** Ninguna voz sin permiso escrito ni la de alguien que solo aparece en un video del cliente.
- **Confirmación.** Si la voz elegida no convence al usuario, cámbiala con `elegir --voz M/V/R` o pide otra alta.

## Tabla de lectura para el script

Este bloque lo lee `voz.py`. Cada fila tiene `palabras` (clave de coincidencia), y `genero` a `null` significa «cualquiera».

```json
{
  "sectores": [
    {"id": "maquinaria-construccion", "palabras": ["maquinaria", "construccion", "obra", "industria", "industrial", "mineria", "agricola", "camion", "gruas", "equipos pesados", "transporte"], "genero": "hombre", "edad": "adulta", "energia": "firme", "timbre": "grave", "ritmo": "medio", "registro": "firme", "porque": "Solidez y experiencia técnica para compradores de equipos y obra."},
    {"id": "moda-belleza-bienestar", "palabras": ["moda", "ropa", "textil", "calzado", "belleza", "cosmetica", "estetica", "bienestar", "spa", "peluqueria", "boutique", "joyeria", "lenceria", "maquillaje", "yoga"], "genero": "mujer", "edad": "adulta joven", "energia": "calida", "timbre": "medio", "ritmo": "medio", "registro": "calido", "porque": "Público habitual de estos sectores; voz cercana y cuidada."},
    {"id": "tecnologia", "palabras": ["tecnologia", "software", "app", "digital", "saas", "datos", "inteligencia artificial", "informatica", "telecomunicaciones", "electronica"], "genero": null, "edad": "adulta", "energia": "clara", "timbre": "neutro", "ritmo": "medio", "registro": "neutro", "porque": "El producto manda; una voz limpia y neutra no sesga la marca."},
    {"id": "salud", "palabras": ["salud", "clinica", "medico", "dental", "dentista", "farmacia", "fisioterapia", "fisio", "hospital", "veterinaria", "veterinario"], "genero": null, "edad": "adulta", "energia": "calmada", "timbre": "medio", "ritmo": "lento", "registro": "neutro", "porque": "Tranquilidad y confianza; el género lo elige el cliente."},
    {"id": "hogar-servicios-tecnicos", "palabras": ["calentador", "caldera", "fontaneria", "fontanero", "climatizacion", "aire acondicionado", "electricidad", "electricista", "reparacion", "reparaciones", "mantenimiento", "instalacion", "instalaciones", "gas", "cerrajeria", "reformas", "servicio tecnico", "tecnico"], "genero": "hombre", "edad": "adulta", "energia": "firme y cercana", "timbre": "medio-grave", "ritmo": "medio", "registro": "firme", "porque": "Servicio técnico a domicilio: una voz de oficio transmite confianza."},
    {"id": "alimentacion-restauracion", "palabras": ["restaurante", "cafe", "cafeteria", "panaderia", "comida", "alimentacion", "bodega", "cocina", "pasteleria", "heladeria", "pizzeria", "supermercado"], "genero": null, "edad": "adulta", "energia": "calida", "timbre": "medio", "ritmo": "medio", "registro": "calido", "porque": "Apetito y cercanía; el tono cálido pesa más que el género."},
    {"id": "educacion-formacion", "palabras": ["educacion", "colegio", "academia", "curso", "cursos", "formacion", "idiomas", "universidad", "escuela", "guarderia"], "genero": "mujer", "edad": "adulta", "energia": "clara y amable", "timbre": "medio", "ritmo": "medio-lento", "registro": "neutro", "porque": "Explicar con claridad; suele funcionar una voz paciente."},
    {"id": "inmobiliaria", "palabras": ["inmobiliaria", "vivienda", "pisos", "casas", "alquiler", "promotora", "hipoteca", "inmueble"], "genero": null, "edad": "adulta", "energia": "firme y cercana", "timbre": "medio", "ritmo": "medio", "registro": "firme", "porque": "Dar seguridad al comprar o alquilar; el género es indiferente."},
    {"id": "defecto", "palabras": [], "genero": null, "edad": "adulta", "energia": "neutra", "timbre": "medio", "ritmo": "medio", "registro": "neutro", "porque": "Sin sector claro: pregunta el sector antes de generar."}
  ],
  "ajustes": {
    "tono": {
      "serio|formal|profesional|tecnico": {"energia": "sobria", "registro": "firme"},
      "cercano|amable|calido|familiar": {"energia": "calida", "registro": "calido"},
      "energico|dinamico|divertido|jovial": {"energia": "enérgica", "registro": "enérgico", "ritmo": "rápido"},
      "premium|lujo|exclusivo|elegante": {"energia": "pausada", "registro": "neutro"}
    },
    "publico": {
      "jovenes|adolescentes|gen z|millennials": {"energia": "enérgica"},
      "empresas|profesionales|b2b|industria": {"energia": "firme"},
      "mayores|tercera edad|senior": {"ritmo": "lento", "energia": "clara"},
      "familias|madres|padres|hogar": {"energia": "calida"}
    }
  }
}
```
