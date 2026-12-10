"""Rutas de recursos del brazo independientes del directorio actual."""
from pathlib import Path

KINOVA = Path(__file__).resolve().parent
CONFIG = KINOVA / "config"
PROYECTO = KINOVA.parent
