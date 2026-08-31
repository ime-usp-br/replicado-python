"""CLI para a tabela relacional de conflitos/choques de horário entre turmas.

Delega toda a lógica para :mod:`replicado.conflitos_horarios`; existe só
como ponto de entrada prático.

Uso
---
    poetry run python scripts/build_conflitos_horarios.py
    poetry run python scripts/build_conflitos_horarios.py --codundclg 45 \\
        --prefixos MAC MAT
    poetry run python scripts/build_conflitos_horarios.py --forcar-extracao \\
        --saida temp/rel_conflitos_horarios.csv
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from replicado.conflitos_horarios import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
