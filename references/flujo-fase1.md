# Flujo de la fase 1, paso a paso

Todos los comandos se lanzan desde la raíz del proyecto. `{SKILL}` es la carpeta de la skill
(`.claude/skills/anuncio-desde-material`). Cliente de ejemplo: `Clientes/acme`. Campaña: `demo`.

## 0. Preparar la campaña

```
python "{SKILL}/scripts/ingesta.py" --cliente Clientes/acme --campaña demo --desde "/ruta/al/material" --copiar
```

Si el usuario ya ha dejado el material en `campañas/demo/entrada/`, omite `--desde`.

## 1. Ingesta

Trae el material (copia por defecto, nunca sobrescribe), clasifica cada archivo por ffprobe y crea `trabajo/inventario.json`
y los proxies de los videos. Es idempotente: si se repite, no cambia nada.

Revisa el resumen: los duplicados exactos aparecen como `duplicado exacto`; los archivos `otro` no se analizan.

## 2. Transcribir los audios del cliente

```
python "{SKILL}/scripts/brief.py" transcribir --cliente Clientes/acme --campaña demo
```

Si un video trae la voz del cliente, añade `--ids <id>`. Escribe `brief-borrador.md`.

## 3. Extraer el encargo y validar

1. Lee `campañas/demo/brief-borrador.md` con Read.
2. Crea la plantilla si no existe: `python "{SKILL}/scripts/brief.py" plantilla --cliente Clientes/acme --campaña demo`.
3. Rellena `campañas/demo/brief.json` con lo que dice el material. En `fuentes` cita el archivo y el tiempo de cada dato.
   **No inventes nada**: lo que no esté en el audio, en la web o en el encargo se deja vacío.
4. Valida: `python "{SKILL}/scripts/brief.py" validar --cliente Clientes/acme --campaña demo`.
5. Si el código de salida es 1, pregunta al usuario cada campo listado, con la pregunta que muestra el validador. No sigas
   hasta que estén los obligatorios.

## 4. Analizar el video

```
python "{SKILL}/scripts/catalogar.py" analizar --cliente Clientes/acme --campaña demo
```

Corta por escenas, mide la calidad, saca el habla de cada tramo y hace las hojas en `banco/hojas/`.
Por video tarda aproximadamente el tiempo de su duración (en CPU, con proxies).

## 5. Describir los segmentos

Para cada hoja de `banco/hojas/`:

1. Ábrela con Read. Cada fila es un segmento con su id, su intervalo y tres fotogramas.
2. En `campañas/demo/trabajo/segmentos/<video_id>.json` rellena, por segmento:
   `descripcion`, `objetos`, `acciones`, `lugar`, `personas`, `texto_en_pantalla`, `es`, `no_es`, `plano`,
   `movimiento_camara`, `calidad.nota_visual`, `usable`, `motivo_no_usable`, `mejor_momento`, `etiquetas` y
   `relevancia.demo` (puntuación 0–1 frente al brief, con su motivo).
3. Usa `references/catalogo-esquema.md` como guía. Describe solo lo que se ve; si no se distingue, escribe «incierto».

Para ver los pendientes: `python "{SKILL}/scripts/catalogar.py" pendientes --cliente Clientes/acme --campaña demo`.

## 6. Fusionar al banco

```
python "{SKILL}/scripts/catalogar.py" fusionar --cliente Clientes/acme --campaña demo
```

Solo entran los segmentos con `descripcion`. Actualiza `banco/catalogo.json` y regenera `banco/catalogo.md`.
Es idempotente: se puede repetir sin duplicar nada.

## 7. Buscar en el banco

```
python "{SKILL}/scripts/catalogar.py" buscar "calentador gas exterior" --cliente Clientes/acme --orientacion vertical
```

## 8. Resumen para el usuario

Di en español claro:
- Qué hay en el material (videos, audios, duplicados, material no utilizable).
- Qué encargo se ha entendido y qué datos faltan del brief.
- Qué segmentos sirven para la campaña y cuáles no, con el motivo.
