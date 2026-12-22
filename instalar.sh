#!/usr/bin/env bash
# Instala o actualiza la skill anuncio-desde-material desde GitHub y comprueba sus dependencias.
#   bash instalar.sh                     → ~/.claude/skills/anuncio-desde-material
#   bash instalar.sh --proyecto RUTA     → RUTA/.claude/skills/anuncio-desde-material
set -euo pipefail

REPO="edensfj/anuncio-desde-material"
NOMBRE="anuncio-desde-material"
BASE="$HOME/.claude"

while [ $# -gt 0 ]; do
  case "$1" in
    --proyecto) BASE="$(cd "$2" && pwd)/.claude"; shift 2 ;;
    -h|--help) echo "Uso: instalar.sh [--proyecto RUTA]   (sin --proyecto instala en ~/.claude/skills)"; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
  esac
done

DESTINO="$BASE/skills/$NOMBRE"
mkdir -p "$BASE/skills"

if [ -d "$DESTINO/.git" ]; then
  echo "Actualizando $DESTINO"
  git -C "$DESTINO" pull --ff-only
elif [ -e "$DESTINO" ]; then
  echo "Ya existe $DESTINO y no es un clon de git. Muévela o bórrala y vuelve a ejecutar." >&2
  exit 1
else
  git clone "https://github.com/$REPO.git" "$DESTINO"
fi

echo
echo "Comprobando dependencias…"
aviso() { echo "  ✗ $1"; }
ok() { echo "  ✓ $1"; }

for c in ffmpeg ffprobe node python3; do
  if command -v "$c" >/dev/null 2>&1; then ok "$c"; else aviso "falta $c"; fi
done
if command -v ffmpeg >/dev/null 2>&1; then
  FILTROS="$(ffmpeg -hide_banner -filters 2>/dev/null || true)"
  for f in xfade loudnorm sidechaincompress subtitles; do
    if grep -q " $f " <<<"$FILTROS"; then ok "ffmpeg: filtro $f"; else aviso "ffmpeg sin el filtro $f"; fi
  done
fi

KIT="${REELS_CODEX_KIT:-$HOME/.reels-codex}"
[ -x "$KIT/python/bin/python3" ] || [ -x "$KIT/python/bin/python" ] \
  && ok "kit de edición en $KIT" \
  || aviso "kit de edición no encontrado en $KIT (instálalo con editar-reels-codex/scripts/instalar.py o define REELS_CODEX_KIT)"

SK="$BASE/skills"
for s in editar-reels-codex clonar-voz; do
  case "$s" in editar-reels-codex) uso="sin música generada" ;; clonar-voz) uso="sin locución" ;; esac
  if [ -f "$SK/$s/SKILL.md" ] || [ -f "$HOME/.claude/skills/$s/SKILL.md" ]; then ok "skill $s"; else aviso "falta la skill $s ($uso)"; fi
done

VH="${VOCES_HOME:-$HOME/Documents/Codex/Voces-locales}"
[ -d "$VH/env" ] && ok "entorno de voces en $VH" || aviso "entorno de voces no encontrado en $VH (define VOCES_HOME)"

echo
echo "Listo: $DESTINO"
echo "Abre una sesión nueva de Claude Code para que aparezca /$NOMBRE."
