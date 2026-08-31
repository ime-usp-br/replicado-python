"""Tabela relacional de conflitos/choques de horário entre turmas históricos.

Gera, para cada semestre (``ano_sem``) e dia da semana, todos os pares de
turmas :math:`(A, B)` do escopo da unidade cujos blocos de horário se
sobrepõem, com ``min_overlap`` (minutos de sobreposição) e a flag
``permite_choque`` (1 se **pelo menos uma** das disciplinas tem
``stapmdcfthor = 'S'`` — o Júpiter admite formalmente conflito para aquele
par, logo ele não é impeditivo para o simulador).

O artefato alimenta o Simulador de Monte Carlo de Demanda (Bottom-Up):
:func:`obter_matriz_conflito_semestre` converte a tabela em uma matriz
NumPy booleana quadrada pronta para checagem em tempo :math:`O(1)`, sem
precisar inflar datasets com produto cartesiano de alunos.

Regras de domínio (validadas na engenharia reversa — ver ``AGENTS.md``):

- **Dia D**: ``dta_corte = dtainitur - dias_corte`` (default 5 dias).
- **Versão da disciplina**: a ``verdis`` da turma é válida só se a versão
  estiver ativa em ``dta_corte`` (``dtaatvdis <= dta_corte`` e
  (``dtadtvdis IS NULL`` ou ``dtadtvdis > dta_corte``)). Turmas com versão
  não-verificável caem fora (não há como aplicar a exceção de conflito
  formal sem a flag da disciplina).
- **Escopo**: prefixos da unidade, ``sufixo >= sufixo_min`` (40),
  ``codtur`` no padrão ``^20\\d{5}$``, anos configurados e
  ``statur != 'D'`` (turma não cancelada).
- **Choque**: ``max(ini_A, ini_B) < min(fim_A, fim_B)`` no **mesmo**
  ``ano_sem`` e **mesmo** ``diasmnocp``.
- **Canônico**: ``codtur_a < codtur_b`` (cada par aparece uma única vez,
  sem reflexo).

Cache (mesmo padrão de ``dataset_alocacao``):

- ``turmagr_full.pkl`` — reaproveita o cache já produzido por
  ``scripts/extrair_cache_replicado.py``.
- ``aux_ocup_conflito_<cod>.pkl`` — OCUPTURMA + PERIODOHORARIO com
  ``verdis``, ``dtainiocp``/``dtafimocp`` (vigência da ocupação) e
  ``horent``/``horsai`` — colunas que o ``aux_ocup_<cod>`` clássico **não**
  tem.
- ``aux_disciplina_conflito_<cod>.pkl`` — DISCIPLINAGR com
  ``dtaatvdis``/``dtadtvdis``/``stapmdcfthor``.

Sem banco/túnel: o módulo só lê os pickles; ``--forcar-extracao`` re-extraí
via ``DB.iter_chunks``/``DB.fetch_all`` (conexão direta não alcançável — ver
``AGENTS.md``).
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .dataset_alocacao import (
    COLS_TURMAGR,
    DatasetConfig,
    _load_pickled,
    _stream_to_pickle,
    filtrar_turmas,
)

SAIDA_DEFAULT = Path("temp/rel_conflitos_horarios.parquet")

# Colunas da tabela de saída (ordem fixa — contrato do simulador).
# O par é canônico: ``codtur_a < codtur_b`` (restrição também aplicada
# no código). ``min_overlap`` = minutos de sobreposição temporal no dia.
# ``permite_choque`` = 1 se alguma disciplina do par tem ``stapmdcfthor='S'``
# (conflito formalmente aceito — não impede a dupla matrícula).
COLUNAS_SAIDA = [
    "ano_sem",
    "coddis_a",
    "codtur_a",
    "sufixo_a",
    "coddis_b",
    "codtur_b",
    "sufixo_b",
    "diasmnocp",
    "min_overlap",
    "permite_choque",
]

# Normalização de dias da semana para a abreviatura pt-BR de 3 letras usada
# na saída (ex.: 'seg', 'ter'). Aceita os valores do Replicado (código Sybase
# tipo '2SG') e variações legíveis já encontradas nos caches.
_MAPA_DIA = {
    "2sg": "seg",
    "seg": "seg",
    "segunda": "seg",
    "segunda-feira": "seg",
    "mon": "seg",
    "3tr": "ter",
    "ter": "ter",
    "terca": "ter",
    "terça": "ter",
    "terca-feira": "ter",
    "terça-feira": "ter",
    "tue": "ter",
    "tues": "ter",
    "4qa": "qua",
    "qua": "qua",
    "quarta": "qua",
    "quarta-feira": "qua",
    "wed": "qua",
    "5qi": "qui",
    "qui": "qui",
    "quinta": "qui",
    "quinta-feira": "qui",
    "thu": "qui",
    "thr": "qui",
    "6sx": "sex",
    "sex": "sex",
    "sexta": "sex",
    "sexta-feira": "sex",
    "fri": "sex",
    "7sb": "sab",
    "sab": "sab",
    "sabado": "sab",
    "sábado": "sab",
    "sat": "sab",
    "1dm": "dom",
    "dom": "dom",
    "domingo": "dom",
    "sun": "dom",
}


def _para_minutos(valor: Any) -> float:
    """Converte horário ``HH:MM`` ou ``HHMM`` em minutos desde 00:00.

    Valores nulos/vazios retornam ``NaN`` (e são descartados a montante).
    """
    if valor is None or (isinstance(valor, float) and np.isnan(valor)):
        return float("nan")
    s = str(valor).strip()
    if not s:
        return float("nan")
    if ":" in s:
        try:
            hh, mm = s.split(":")
            return float(hh) * 60 + float(mm)
        except ValueError:
            return float("nan")
    s = s.zfill(4)
    try:
        return float(s[:2]) * 60 + float(s[2:])
    except ValueError:
        return float("nan")


def _normalizar_dia(dia: Any) -> str | float:
    """Normaliza ``diasmnocp`` para a abreviatura de 3 letras (``seg``...).

    Valores vazios retornam ``NaN``. Códigos desconhecidos são mantidos em
    minúsculas (sem quebrar o pipeline).
    """
    if dia is None or (isinstance(dia, float) and np.isnan(dia)):
        return float("nan")
    s = str(dia).strip().lower()
    if not s:
        return float("nan")
    return s if s not in _MAPA_DIA else _MAPA_DIA[s]


def _schema_vazio() -> pd.DataFrame:
    """DataFrame vazio com o esquema contratual (dtypes parquet estáveis)."""
    df = pd.DataFrame()
    df["ano_sem"] = pd.Series(dtype="int32")
    df["coddis_a"] = pd.Series(dtype="str")
    df["codtur_a"] = pd.Series(dtype="str")
    df["sufixo_a"] = pd.Series(dtype="int16")
    df["coddis_b"] = pd.Series(dtype="str")
    df["codtur_b"] = pd.Series(dtype="str")
    df["sufixo_b"] = pd.Series(dtype="int16")
    df["diasmnocp"] = pd.Series(dtype="str")
    df["min_overlap"] = pd.Series(dtype="int16")
    df["permite_choque"] = pd.Series(dtype="bool")
    return df


# ---------------------------------------------------------------------------
# Carga de dados (cache + streaming seguro)
# ---------------------------------------------------------------------------
def carregar_dados_conflitos(
    cfg: DatasetConfig, forcar: bool = False
) -> dict[str, pd.DataFrame]:
    """Carrega/cacheia as tabelas necessárias à detecção de conflitos.

    - ``turmas``: reaproveita ``turmagr_full.pkl`` (já produzido por
      ``scripts/extrair_cache_replicado.py``).
    - ``ocup``: OCUPTURMA + PERIODOHORARIO amarradas por
      ``(coddis, verdis, codtur)``, com ``dtainiocp``/``dtafimocp``.
    - ``disciplina``: DISCIPLINAGR com ``dtaatvdis``/``dtadtvdis`` e a flag
      ``stapmdcfthor``.

    ``forcar=True`` re-extraí do banco (via :func:`_stream_to_pickle`);
    caso contrário lê do cache sem bater no banco.
    """
    dados: dict[str, pd.DataFrame] = {}
    cod = cfg.codundclg
    cache = cfg.cache_dir

    c = cache / "turmagr_full.pkl"
    if c.exists() and not forcar:
        dados["turmas"] = _load_pickled(c)
    else:
        dados["turmas"] = _stream_to_pickle(
            c, f"SELECT {COLS_TURMAGR} FROM TURMAGR", "TURMAGR"
        )
    t = dados["turmas"].copy()
    t["coddis"] = t["coddis"].astype(str).str.strip().str.upper()
    t["codtur"] = t["codtur"].astype(str).str.strip()
    dados["turmas"] = t

    c = cache / f"aux_ocup_conflito_{cod}.pkl"
    if c.exists() and not forcar:
        dados["ocup"] = _load_pickled(c)
    else:
        dados["ocup"] = _stream_to_pickle(
            c,
            "SELECT O.coddis, O.verdis, O.codtur, O.codperhor, O.diasmnocp, "
            "O.dtainiocp, O.dtafimocp, P.horent, P.horsai "
            "FROM OCUPTURMA O "
            "INNER JOIN PERIODOHORARIO P ON O.codperhor = P.codperhor "
            "INNER JOIN DISCIPGRCODIGO DC ON O.coddis = DC.coddis "
            f"WHERE DC.codclg = {cod}",
            "OCUPTURMA+P. HORARIO",
        )
    o = dados["ocup"].copy()
    if len(o):
        o["coddis"] = o["coddis"].astype(str).str.strip().str.upper()
        o["codtur"] = o["codtur"].astype(str).str.strip()
    dados["ocup"] = o

    c = cache / f"aux_disciplina_conflito_{cod}.pkl"
    if c.exists() and not forcar:
        dados["disciplina"] = _load_pickled(c)
    else:
        dados["disciplina"] = _stream_to_pickle(
            c,
            "SELECT coddis, verdis, dtaatvdis, dtadtvdis, stapmdcfthor "
            "FROM DISCIPLINAGR",
            "DISCIPLINAGR",
        )
    d = dados["disciplina"].copy()
    if len(d):
        d["coddis"] = d["coddis"].astype(str).str.strip().str.upper()
    dados["disciplina"] = d
    return dados


# ---------------------------------------------------------------------------
# Detecção de conflitos
# ---------------------------------------------------------------------------
def _filtrar_versao_ativa(
    cfg: DatasetConfig, turmas: pd.DataFrame, disciplina: pd.DataFrame
) -> pd.DataFrame:
    """Mantém só turmas cuja ``verdis`` está ativa no Dia D da turma.

    Versão ativa em ``dta_corte`` = ``dtaatvdis <= dta_corte`` e
    (``dtadtvdis`` nula ou ``> dta_corte``). Turmas cuja versão não é
    verificável (sem linha/tabela de disciplina ou sem ativação) são
    descartadas — sem a flag ``stapmdcfthor`` da versão correta não dá para
    aplicar a exceção de conflito formal.
    """
    if not len(disciplina) or "verdis" not in disciplina.columns:
        print(
            "[aviso] DISCIPLINAGR sem verdis/flag — todas as turmas "
            "descartadas (sem como aplicar a exceção de conflito formal).",
            file=sys.stderr,
        )
        return turmas.iloc[0:0]

    base = turmas[["coddis", "verdis", "codtur"]].copy()
    base["dta_corte"] = pd.to_datetime(
        turmas["dtainitur"], errors="coerce"
    ) - pd.Timedelta(days=cfg.dias_corte)

    disc = disciplina[["coddis", "verdis", "dtaatvdis", "dtadtvdis"]].copy()
    disc = disc.drop_duplicates(subset=["coddis", "verdis"])
    disc["dtaatvdis"] = pd.to_datetime(disc["dtaatvdis"], errors="coerce")
    disc["dtadtvdis"] = pd.to_datetime(disc["dtadtvdis"], errors="coerce")

    m = base.merge(disc, on=["coddis", "verdis"], how="left", indicator=True)
    ativo = (
        m["_merge"].eq("both")
        & m["dta_corte"].notna()
        & m["dtaatvdis"].notna()
        & (m["dtaatvdis"] <= m["dta_corte"])
        & (m["dtadtvdis"].isna() | (m["dtadtvdis"] > m["dta_corte"]))
    )
    chave = m.loc[ativo, ["coddis", "verdis", "codtur"]]
    out = turmas.merge(chave, on=["coddis", "verdis", "codtur"], how="inner")
    return out.reset_index(drop=True)


def _detectar_pares_conflitantes(
    t: pd.DataFrame, ocup: pd.DataFrame, disciplina: pd.DataFrame
) -> pd.DataFrame:
    """Self-join dos blocos de horário por (``ano_sem``, ``diasmnocp``).

    Retorna o DataFrame final no esquema :data:`COLUNAS_SAIDA` (vazio se não
    houver nenhum choque).
    """
    o = ocup[["coddis", "verdis", "codtur", "diasmnocp", "horent", "horsai"]].copy()
    o = o.merge(
        t[["coddis", "verdis", "codtur", "ano_sem", "sufixo"]],
        on=["coddis", "verdis", "codtur"],
        how="inner",
    )
    if not len(o):
        return _schema_vazio()

    o["diasmnocp"] = o["diasmnocp"].map(_normalizar_dia)
    o = o.dropna(subset=["diasmnocp"])
    o["ini"] = o["horent"].map(_para_minutos)
    o["fim"] = o["horsai"].map(_para_minutos)
    o = o.dropna(subset=["ini", "fim"])
    o = o[o["fim"] > o["ini"]]

    perm = disciplina[["coddis", "verdis", "stapmdcfthor"]].copy()
    perm = perm.drop_duplicates(subset=["coddis", "verdis"])
    o = o.merge(perm, on=["coddis", "verdis"], how="left")
    o["permite_choque"] = (
        o["stapmdcfthor"].fillna("").astype(str).str.strip().str.upper().eq("S")
    )
    o["permite_choque"] = o["permite_choque"].astype(bool)
    if not len(o):
        return _schema_vazio()

    # Cada linha de ``o`` é um bloco (turma × dia × horário); o self-join por
    # (ano_sem, diasmnocp) varre todos os pares possíveis no mesmo dia.
    pares = o.merge(o, on=["ano_sem", "diasmnocp"], suffixes=("_a", "_b"))
    # Par canônico: (A, B) sem reflexo.
    pares = pares[pares["codtur_a"] < pares["codtur_b"]]
    if not len(pares):
        return _schema_vazio()

    # max(ini_a, ini_b) < min(fim_a, fim_b)
    pares = pares[pares["ini_a"] < pares["fim_b"]]
    pares = pares[pares["ini_b"] < pares["fim_a"]]
    if not len(pares):
        return _schema_vazio()

    pares["min_overlap"] = (
        np.minimum(pares["fim_a"], pares["fim_b"])
        - np.maximum(pares["ini_a"], pares["ini_b"])
    ).astype(int)
    pares["permite_choque"] = (
        pares["permite_choque_a"] | pares["permite_choque_b"]
    ).astype(bool)

    # Uma mesma turma pode ter 2 blocos no mesmo dia → mesmo par vira 2
    # linhas candidatas. Colapsa para 1 linha por (par, dia) com a maior
    # sobreposição (pico de choque simultâneo) e flag OR.
    grupos = [
        "ano_sem",
        "coddis_a",
        "codtur_a",
        "sufixo_a",
        "coddis_b",
        "codtur_b",
        "sufixo_b",
        "diasmnocp",
    ]
    pares = (
        pares.groupby(grupos, dropna=False)
        .agg(
            min_overlap=("min_overlap", "max"),
            permite_choque=("permite_choque", "any"),
        )
        .reset_index()
    )

    out = pares[COLUNAS_SAIDA].copy()
    out["ano_sem"] = out["ano_sem"].astype("int32")
    out["sufixo_a"] = out["sufixo_a"].astype("int16")
    out["sufixo_b"] = out["sufixo_b"].astype("int16")
    out["min_overlap"] = out["min_overlap"].astype("int16")
    out["permite_choque"] = out["permite_choque"].astype(bool)
    return out.sort_values(
        ["ano_sem", "diasmnocp", "codtur_a", "codtur_b"]
    ).reset_index(drop=True)


def extrair_conflitos_horarios(
    cfg: DatasetConfig, dados: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    """Constrói a tabela relacional de pares conflitantes do escopo.

    ``dados`` deve conter as chaves ``turmas``, ``ocup`` e ``disciplina``
    (produzidas por :func:`carregar_dados_conflitos`). Aplica o escopo da
    unidade (prefixos/sufixo/anos), remove turmas canceladas, confere a
    versão da disciplina no Dia D e detecta os choques por semestre/dia.
    """
    turmas = dados["turmas"]
    ocup = dados.get("ocup", pd.DataFrame())
    disciplina = dados.get("disciplina", pd.DataFrame())

    t = filtrar_turmas(cfg, turmas)
    n_antes = len(t)
    t = t[t["statur"] != "D"].copy()
    print(f"Turmas no escopo: {len(t)} (removidas {n_antes - len(t)} canceladas)")

    t = _filtrar_versao_ativa(cfg, t, disciplina)
    print(f"Turmas com versão ativa no Dia D: {len(t)}")

    return _detectar_pares_conflitantes(t, ocup, disciplina)


# ---------------------------------------------------------------------------
# Consumo em O(1) para o simulador
# ---------------------------------------------------------------------------
def obter_matriz_conflito_semestre(
    df_conflitos: pd.DataFrame, ano_sem: int, lista_codtur: list[str]
) -> np.ndarray:
    """Matriz booleana quadrada ``N x N`` de conflitos de um semestre.

    ``lista_codtur`` = turmas ofertadas no semestre (ordem preservada).
    ``matriz[i, j] = True`` se as turmas ``i`` e ``j`` têm pelo menos um
    choque de horário no semestre (par presente na tabela relacional, em
    qualquer dia). Matriz simétrica; diagonal falsa; checagem posterior em
    O(1). Pares com ``permite_choque=1`` entram na matriz — o simulador
    decide sobre eles a partir da flag na tabela relacional.
    """
    n = len(lista_codtur)
    matriz = np.zeros((n, n), dtype=bool)
    if n == 0 or df_conflitos is None or df_conflitos.empty:
        return matriz

    pos = {c: i for i, c in enumerate(lista_codtur)}
    m = df_conflitos
    sel = m[
        (m["ano_sem"] == int(ano_sem))
        & m["codtur_a"].isin(lista_codtur)
        & m["codtur_b"].isin(lista_codtur)
    ]
    for a, b in zip(sel["codtur_a"], sel["codtur_b"], strict=False):
        i, j = pos[a], pos[b]
        matriz[i, j] = True
        matriz[j, i] = True
    return matriz


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Iterable[str] | None = None) -> int:
    """CLI do construtor de conflitos de horário.

    Uso::

        poetry run python scripts/build_conflitos_horarios.py
        poetry run python scripts/build_conflitos_horarios.py --codundclg 45 \\
            --prefixos MAC MAT --saida temp/rel_conflitos_horarios.csv
        poetry run python scripts/build_conflitos_horarios.py --forcar-extracao
    """
    import argparse

    p = argparse.ArgumentParser(
        description=(
            "Gera a tabela relacional de conflitos/choques de horário "
            "entre turmas (2010–ano corrente) para o simulador Monte Carlo."
        )
    )
    p.add_argument(
        "--codundclg",
        type=int,
        default=None,
        help="Colegiado/unidade (obrigatório se REPLICADO_CODUNDCLG ausente).",
    )
    p.add_argument("--prefixos", nargs="+", default=None, help="Prefixos de disciplina")
    p.add_argument("--sufixo-min", type=int, default=None)
    p.add_argument("--ano-min", type=int, default=None)
    p.add_argument("--ano-max", type=int, default=None)
    p.add_argument(
        "--dias-corte",
        type=int,
        default=None,
        help="Dias antes do início da turma que definem o Dia D (default 5).",
    )
    p.add_argument(
        "--forcar-extracao",
        action="store_true",
        help="Reextrai TURMAGR/OCUPTURMA/DISCIPLINAGR do banco (cache próprio).",
    )
    p.add_argument(
        "--saida",
        type=Path,
        default=None,
        help=f"Arquivo de saída (default {SAIDA_DEFAULT}; .parquet ou .csv).",
    )
    args = p.parse_args(list(argv) if argv is not None else None)

    overrides: dict[str, Any] = {}
    if args.codundclg is not None:
        overrides["codundclg"] = args.codundclg
    if args.prefixos:
        overrides["prefixos"] = tuple(args.prefixos)
    if args.sufixo_min is not None:
        overrides["sufixo_min"] = args.sufixo_min
    if args.ano_min is not None:
        overrides["ano_min"] = args.ano_min
    if args.ano_max is not None:
        overrides["ano_max"] = args.ano_max
    if args.dias_corte is not None:
        overrides["dias_corte"] = args.dias_corte
    overrides["saida"] = args.saida or SAIDA_DEFAULT

    cfg = DatasetConfig.from_env(**overrides)
    print(
        f"=== DatasetConfig ===\n  codundclg: {cfg.codundclg}\n"
        f"  prefixos: {cfg.prefixos}\n  anos: {cfg.ano_min}-{cfg.ano_max}\n"
        f"  dias_corte: {cfg.dias_corte}\n  saida: {cfg.saida}"
    )

    dados = carregar_dados_conflitos(cfg, forcar=args.forcar_extracao)
    df = extrair_conflitos_horarios(cfg, dados)

    cfg.saida.parent.mkdir(parents=True, exist_ok=True)
    if cfg.saida.suffix.lower() == ".parquet":
        df.to_parquet(cfg.saida, index=False)
    else:
        df.to_csv(cfg.saida, index=False)
    n_choque = int((~df["permite_choque"]).sum()) if len(df) else 0
    print(
        f"\nTabela de conflitos salva em {cfg.saida} "
        f"({len(df)} pares, {n_choque} impeditivos)"
    )
    return 0


__all__ = [
    "COLUNAS_SAIDA",
    "SAIDA_DEFAULT",
    "carregar_dados_conflitos",
    "extrair_conflitos_horarios",
    "main",
    "obter_matriz_conflito_semestre",
]


if __name__ == "__main__":
    sys.exit(main())
