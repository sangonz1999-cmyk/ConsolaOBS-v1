"""Guarda el orden y los colores actuales de esta PC como configuración
por defecto del programa (carpeta defaults/). Úsalo después de ordenar y
pintar los pads, y antes de commitear / armar la Release:

    python guardar_defaults.py

armar_release.py ya lo hace solo al armar los ZIP; esto sirve para
dejarlo también en el repositorio."""
import os
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)

from consola_obs import config_defaults  # noqa: E402


def main():
    hechos = config_defaults.exportar(os.path.join(RAIZ, "config"), os.path.join(RAIZ, "defaults"))
    if hechos:
        print("Guardado en defaults/: " + ", ".join(hechos))
        return 0
    print("No había nada para guardar (falta config/config_soundboard.json o está vacío).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
