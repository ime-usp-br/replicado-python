"""Gera o CSV anonimizado de ingressantes IME 2018-2025 com trajetória no 1º ano.

Ver :mod:`replicado.ingressantes_evasao` e
``metadata/relatorio_ingressantes_evasao.md``. Roda **sem túnel** sobre o cache
local (``temp/cache_maquina_tempo/``); use ``--forcar-extracao`` apenas para
renovar o cache no banco (requer túnel SSH — ver ``AGENTS.md``).

Uso:
    poetry run python scripts/extrair_ingressantes_evasao.py
    poetry run python scripts/extrair_ingressantes_evasao.py --forcar-extracao
    poetry run python scripts/extrair_ingressantes_evasao.py --saida temp/ing.csv

Saída default: temp/dataset_ingressantes_evasao.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from replicado.ingressantes_evasao import (  # noqa: E402
    ANO_ING_MAX_DEFAULT,
    ANO_ING_MIN_DEFAULT,
    SAIDA_DEFAULT,
    IngressantesEvasaoConfig,
    gerar,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--forcar-extracao",
        action="store_true",
        help="Re-extrai do banco os auxiliares e fatias de histórico (túnel SSH).",
    )
    ap.add_argument("--saida", type=Path, default=SAIDA_DEFAULT)
    ap.add_argument("--codundclg", type=int, default=None)
    ap.add_argument("--prefixos", nargs="+", default=None)
    ap.add_argument("--ano-ing-min", type=int, default=ANO_ING_MIN_DEFAULT)
    ap.add_argument("--ano-ing-max", type=int, default=ANO_ING_MAX_DEFAULT)
    args = ap.parse_args(argv)

    overrides: dict = {
        "saida": args.saida,
        "ano_ing_min": args.ano_ing_min,
        "ano_ing_max": args.ano_ing_max,
    }
    if args.codundclg is not None:
        overrides["codundclg"] = args.codundclg
    if args.prefixos:
        overrides["prefixos"] = tuple(args.prefixos)

    cfg = IngressantesEvasaoConfig.from_env(**overrides)
    gerar(cfg, forcar=args.forcar_extracao)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
