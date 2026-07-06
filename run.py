"""Ponto de entrada único — Eduit Insights.

Uso:
    python run.py --serve
    python run.py --rgm 47546751 --from-siaa-http --debug
    python run.py process <rgm|arquivo.json>
    python run.py latest <rgm>
"""
from __future__ import annotations

import sys
from pathlib import Path

# Garante que a raiz do projeto está no sys.path
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.env_loader import load_project_env  # noqa: E402

load_project_env()

from src.demo import main  # noqa: E402

if __name__ == "__main__":
    main()
