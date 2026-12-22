"""Hace que cada script corra con el intérprete del kit de edición (el que tiene faster-whisper, numpy y PIL).

Se importa al principio de cada script. Si el intérprete actual no es el del kit, reemplaza el proceso por el del kit
con los mismos argumentos; si el kit no existe, no hace nada y el script avisará de lo que falte.
La ruta del kit la resuelve _kit.ruta_kit() (variable REELS_CODEX_KIT o ~/.reels-codex).
"""
import os
import sys

import _kit

_MARCA = "ANUNCIO_EN_KIT"


def _mismo(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _relanzar():
    destino = _kit.python_kit()
    if not destino or os.environ.get(_MARCA) or _mismo(sys.executable, destino):
        return
    os.environ[_MARCA] = "1"
    os.environ.setdefault("PYTHONUTF8", "1")
    argv = [destino, os.path.abspath(sys.argv[0]), *sys.argv[1:]]
    if os.name == "nt":  # Windows no reemplaza el proceso con exec: se lanza y se devuelve su código
        import subprocess
        try:
            sys.exit(subprocess.call(argv))
        except KeyboardInterrupt:
            sys.exit(130)
    os.execv(destino, argv)


_relanzar()
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
