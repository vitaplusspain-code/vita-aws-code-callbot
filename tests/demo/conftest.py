"""Los módulos del frontal viven en `demo/` y se importan sin prefijo."""

import sys
from pathlib import Path

RUTA_DEMO = str(Path(__file__).resolve().parents[2] / "demo")
if RUTA_DEMO not in sys.path:
    sys.path.insert(0, RUTA_DEMO)
