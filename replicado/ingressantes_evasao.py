"""Dataset anonimizado de **ingressantes da graduação do IME** (2018-2025) com
variáveis socioeconômicas e de trajetória no **1º ano** — insumo para estudo de
escolha de curso, evasão e retenção (pedido do Prof. Anatoly Yambartsev).

Granularidade
-------------
Uma linha = um **evento de ingresso** ``(codpes, codcur, codhab, codpgm)`` com
``dtaing`` (PROGRAMAGR) no ano em ``[ano_ing_min, ano_ing_max]``. Inclui
reingressos (``codpgm >= 2``), que são eventos legítimos.

Trajetória
----------
Para cada ingresso define-se o **1º ano** = semestre de ingresso + o semestre
letivo seguinte (2 semestres). O **marco do 1º ano** é o fim letivo desse
segundo semestre, obtido da CALENDGR (``Per Recup``, 2010-2019) ou, no
fallback, do maior ``dtafimtur`` plausível da TURMAGR (2020+). O **snapshot
atual** usa a data de execução do script.

Regra de Ouro (Point-in-Time)
-----------------------------
- Vínculo: último ``HISTPROGGR.stapgm`` por ``(codpes, codpgm)`` com
  ``dtaoco <=`` marco (1º ano) ou ``<=`` data atual. Lógica por **exclusão**
  (``MORTO_STAPGM``), reusada de :mod:`replicado.dataset_aluno`.
- Notas/trancamentos/reprovações: só registros já **consolidados** no marco
  (``dtaultalt <=`` marco), evitando usar informação futura.

Socioeconômicas
---------------
O questionário FUVEST (``QUESTIONARIO``/``QUESTOESPESQUISA``/
``ALTERNATIVAQUESTAO``/``RESPOSTASQUESTAO``) **não existe na réplica acessível**
(ver ``metadata/questionario_fuvest_map.md`` e
``scripts/inspecionar_questionario_fuvest.py``). Portanto:

- ``renda_familiar_faixa``, ``num_moradores``, ``renda_per_capita_faixa`` e
  ``tipo_escola_em`` saem **vazias** (``tem_questionario=0``).
- ``raca_cor`` usa a fonte alternativa documentada
  (``COMPLPESSOA.codraccor`` → ``RACACOR.dscraccor``).

Privacidade (LGPD)
------------------
Ao final, ``codpes`` é mapeado para ``id_aluno`` sequencial e determinístico
(``ALU_0001``); nenhum nome/e-mail/documento e nenhuma data exata de ingresso
ou de evento entram no CSV (apenas ano/semestre).

Uso
---
    poetry run python scripts/extrair_ingressantes_evasao.py
    poetry run python scripts/extrair_ingressantes_evasao.py --forcar-extracao
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from tqdm import tqdm

from .connection import DB
from .dataset_alocacao import DatasetConfig
from .dataset_aluno import (
    RSTFM_APROVACAO,
    RSTFM_REPROVACAO,
    _anonimizar_alunos,
    _carregar_hist_aluno,
)
from .dataset_macrosensores import _fim_t1_calendgr, _fim_t1_turmagr

SAIDA_DEFAULT = Path("temp/dataset_ingressantes_evasao.csv")

ANO_ING_MIN_DEFAULT = 2018
ANO_ING_MAX_DEFAULT = 2025

# ``HISTPROGGR.stapgm`` que **não** matam o vínculo (lógica por exclusão —
# ver AGENTS.md/dataset_aluno._alunos_ativos).
STAPGM_ATIVO: frozenset[str] = frozenset({"A", "H", "R", "EH"})
STAPGM_LABELS: dict[str, str] = {
    "A": "ativo",
    "H": "ativo",
    "R": "ativo",
    "EH": "ativo",
    "T": "trancado",
    "S": "suspenso",
    "E": "encerrado",
    "P": "pendente",
}

# Colunas de ``novo aux`` (cache próprio), uma por escopo.
AUX_TIPOS: tuple[tuple[str, str], ...] = (
    ("tipoingresso", "SELECT tiping, tipingigl, tipingxmlmec FROM TIPOINGRESSOGR"),
    ("racacor", "SELECT codraccor, dscraccor FROM RACACOR"),
)


@dataclass(frozen=True)
class IngressantesEvasaoConfig(DatasetConfig):
    """Escopo + janela de ingresso do dataset de ingressantes/evasão."""

    ano_ing_min: int = ANO_ING_MIN_DEFAULT
    ano_ing_max: int = ANO_ING_MAX_DEFAULT
    # Data de corte do snapshot "atual" (default: execução). Permite
    # reprodutibilidade em testes/auditoria.
    dta_atual: pd.Timestamp | None = None
    saida: Path = SAIDA_DEFAULT

    @classmethod
    def from_env(cls, **overrides: Any) -> IngressantesEvasaoConfig:
        def env_int(name: str) -> int | None:
            v = os.getenv(name)
            return int(v) if v and v.strip() else None

        for name, field in (
            ("REPLICADO_ING_ANO_MIN", "ano_ing_min"),
            ("REPLICADO_ING_ANO_MAX", "ano_ing_max"),
        ):
            v = env_int(name)
            if v is not None:
                overrides.setdefault(field, v)
        return super().from_env(**overrides)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Data de referência + fim de semestre
# ---------------------------------------------------------------------------
def _dta_atual(cfg: IngressantesEvasaoConfig) -> pd.Timestamp:
    return cfg.dta_atual if cfg.dta_atual is not None else pd.Timestamp.today().normalize()


def _sem_de_data(dta: pd.Timestamp) -> int:
    """``ano*10+sem`` (sem∈{1,2}) do semestre letivo da data (mês > 6 ⇒ 2S)."""
    if pd.isna(dta):
        return 0
    return int(dta.year) * 10 + (2 if dta.month > 6 else 1)


def _prox_semestre(ano_sem: int) -> int:
    """Semestre letivo seguinte na sequência (1S N → 2S N → 1S N+1)."""
    ano, sem = ano_sem // 10, ano_sem % 10
    return (ano + 1) * 10 + 1 if sem == 2 else ano * 10 + 2


def _fim_semestre_map(dados: dict[str, pd.DataFrame]) -> dict[int, pd.Timestamp]:
    """Mapa ``ano_sem`` → data de fim letivo (fallback TURMAGR 2020+).

    Reusa os helpers de :mod:`replicado.dataset_macrosensores`: a CALENDGR
    (``Per Recup``) tem a autoridade até 2019; depois disso o fim real é
    aproximado pelo maior ``dtafimtur`` plausível da TURMAGR.
    """
    cal = dados.get("calend")
    calend_map = _fim_t1_calendgr(cal) if cal is not None else {}
    fb_map = _fim_t1_turmagr(dados.get("turmas"))
    out = dict(fb_map)
    out.update(calend_map)  # CALENDGR prevalece
    return out


def _fim_semestre(ano_sem: int, fim_map: dict[int, pd.Timestamp]) -> pd.Timestamp:
    """Fim letivo de ``ano_sem``; heurística determinística se ausente."""
    if ano_sem in fim_map:
        return pd.Timestamp(fim_map[ano_sem])
    ano, sem = ano_sem // 10, ano_sem % 10
    if sem == 2:
        return pd.Timestamp(year=ano + 1, month=2, day=15)
    return pd.Timestamp(year=ano, month=7, day=15)


# ---------------------------------------------------------------------------
# Carga de dados
# ---------------------------------------------------------------------------
def _extrair_aux_ing(
    cfg: IngressantesEvasaoConfig, forcar: bool
) -> dict[str, pd.DataFrame]:
    """Extrai/cacheia os auxiliares novos (``tiping``, ``TIPOINGRESSOGR``,
    ``COMPLPESSOA`` e ``RACACOR``) restritos ao escopo da unidade."""
    cod = cfg.codundclg
    cache = cfg.cache_dir
    out: dict[str, pd.DataFrame] = {}

    # Tabelas de referência (sem filtro de codpes).
    for chave, query in AUX_TIPOS:
        c = cache / f"aux_{chave}_{cod}.pkl"
        if c.exists() and not forcar:
            out[chave] = pd.read_pickle(c)
        else:
            out[chave] = pd.DataFrame(DB.fetch_all(query))
            out[chave].to_pickle(c)

    # PROGRAMAGR × HABILPROGGR (um programa pode ter VÁRIAS linhas de
    # habilitação ao longo do curso — ciclo básico/ênfase/turno). A unidade
    # de ingresso é o *programa* (codpes, codpgm); a habilitação de ingresso é
    # a de menor ``dtaini``. Este aux carrega tudo que `montar_coorte` precisa.
    c = cache / f"aux_habilprog_programa_{cod}.pkl"
    if c.exists() and not forcar:
        out["habilprog_programa"] = pd.read_pickle(c)
    else:
        q = (
            "SELECT P.codpes, P.codpgm, P.tiping, P.dtaing, "
            "       HP.codcur, HP.codhab, HP.dtaini, HP.dtafim, HP.dtaclcgru "
            "FROM PROGRAMAGR P "
            "INNER JOIN HABILPROGGR HP "
            "  ON P.codpes = HP.codpes AND P.codpgm = HP.codpgm "
            "INNER JOIN CURSOGR C ON HP.codcur = C.codcur "
            f"WHERE C.codclg = {cod}"
        )
        out["habilprog_programa"] = _stream(c, q, "aux:habilprog_programa")
    hp = out["habilprog_programa"].copy()
    if len(hp):
        hp["tiping"] = hp["tiping"].astype(str).str.strip()
        for col in ("dtaing", "dtaini", "dtafim", "dtaclcgru"):
            hp[col] = pd.to_datetime(hp[col], errors="coerce")
    out["habilprog_programa"] = hp

    # COMPLPESSOA (raça/cor — fallback do questionário FUVEST).
    c = cache / f"aux_complpessoa_{cod}.pkl"
    if c.exists() and not forcar:
        out["complpessoa"] = pd.read_pickle(c)
    else:
        q = (
            "SELECT CP.codpes, CP.codraccor FROM COMPLPESSOA CP "
            "WHERE CP.codpes IN ( "
            "  SELECT DISTINCT HP.codpes FROM HABILPROGGR HP "
            "  INNER JOIN CURSOGR C ON HP.codcur = C.codcur "
            f"  WHERE C.codclg = {cod})"
        )
        out["complpessoa"] = _stream(c, q, "aux:complpessoa")
    return out


def _stream(caminho: Path, query: str, desc: str) -> pd.DataFrame:
    """Extrai uma query via streaming tqdm (com COUNT) e grava em pickle.

    Wrapper local para não depender de import privado de outro módulo.
    """
    n = DB.fetch_count(f"SELECT COUNT(*) AS c FROM ({query}) AS __t")
    chunks: list[pd.DataFrame] = []
    bar = tqdm(
        DB.iter_chunks(query),
        total=0 if n == 0 else None,
        desc=desc,
        unit="ln",
        unit_scale=True,
    )
    try:
        bar.reset(total=n)
        for chunk in bar:
            chunks.append(chunk)
    finally:
        bar.close()
    df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
    df.to_pickle(caminho)
    return df


def carregar_dados_evasao(
    cfg: IngressantesEvasaoConfig, forcar: bool = False
) -> dict[str, pd.DataFrame]:
    """Carrega o cache de ``dataset_alocacao``/``dataset_aluno`` (habilitação,
    curso, disciplina, calendário, HISTPROGGR, HISTESCOLARGR com notas) e
    adiciona os auxiliares do escopo (``tiping``, raça/cor)."""
    from .dataset_alocacao import carregar_dados

    dados = carregar_dados(cfg, forcar=forcar)
    dados["hist_aluno"] = _carregar_hist_aluno(cfg, forcar=forcar)  # type: ignore[arg-type]
    dados.update(_extrair_aux_ing(cfg, forcar))
    return dados


# ---------------------------------------------------------------------------
# Coorte de ingressos
# ---------------------------------------------------------------------------
def montar_coorte(
    cfg: IngressantesEvasaoConfig, dados: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    """Seleciona **um evento por programa** (``codpes, codpgm``) e deriva marcos.

    Um programa pode ter várias linhas de HABILPROGGR (troca de habilitação/
    ênfase/turno no meio do curso, ex.: ciclo básico → especialização). O
    critério de "um ingresso" é o **programa** (`PROGRAMAGR.codpgm`), não a
    combinação curso×habilitação. A linha mantida é a **habilitação de
    ingresso** (menor ``dtaini``); a colação de grau é o maior ``dtaclcgru``
    do programa.
    """
    hp = dados["habilprog_programa"].copy()
    hp = hp[hp["codpes"].notna() & hp["codpgm"].notna()].copy()
    hp["codpes"] = hp["codpes"].astype(int)
    hp["codpgm"] = hp["codpgm"].astype(int)
    hp = hp[hp["dtaing"].notna()].copy()
    hp["ano_ingresso"] = hp["dtaing"].dt.year.astype(int)
    hp = hp[hp["ano_ingresso"].between(cfg.ano_ing_min, cfg.ano_ing_max)].copy()
    if not len(hp):
        return hp

    # Agregados por programa (para auditoria e para formado).
    colac = (
        hp.groupby(["codpes", "codpgm"])["dtaclcgru"]
        .max()
        .rename("dtaclcgru_prog")
    )
    nhab = hp.groupby(["codpes", "codpgm"]).size().rename("qtd_habilitacoes_programa")
    # Habilitação de ingresso = menor dtaini (NaT por último); desempate por
    # codcur/codhab para reprodutibilidade.
    hp = hp.sort_values(
        ["codpes", "codpgm", "dtaini", "codcur", "codhab"], na_position="last"
    )
    coorte = hp.drop_duplicates(["codpes", "codpgm"], keep="first").copy()
    coorte = coorte.merge(colac, on=["codpes", "codpgm"], how="left")
    coorte = coorte.merge(nhab, on=["codpes", "codpgm"], how="left")

    coorte["semestre_ingresso"] = np.where(
        coorte["dtaing"].dt.month > 6, 2, 1
    ).astype(int)
    coorte["ano_sem_ingresso"] = (
        coorte["ano_ingresso"] * 10 + coorte["semestre_ingresso"]
    )
    coorte["ano_sem_fim_1ano"] = coorte["ano_sem_ingresso"].map(_prox_semestre)

    fim_map = _fim_semestre_map(dados)
    coorte["dta_fim_1ano"] = coorte["ano_sem_fim_1ano"].map(
        lambda s: _fim_semestre(int(s), fim_map)
    )
    # Flag de fonte do marco: 1 = CALENDGR, 0 = fallback TURMAGR, NaN = nenhum.
    cal = dados.get("calend")
    cal_map = _fim_t1_calendgr(cal) if cal is not None else {}
    fb_map = _fim_t1_turmagr(dados.get("turmas"))

    def _fonte(s: int) -> float:
        if int(s) in cal_map:
            return 1
        return 0 if int(s) in fb_map else np.nan

    coorte["macro_fonte_calend"] = coorte["ano_sem_fim_1ano"].map(_fonte)
    coorte["_row_id"] = np.arange(len(coorte))

    # Enriquecimento: curso, habilitação, turno e modalidade de ingresso.
    if "curso" in dados and len(dados["curso"]):
        cur = dados["curso"][["codcur", "nomcur"]].drop_duplicates("codcur")
        coorte = coorte.merge(cur, on="codcur", how="left")
    if "habilit" in dados and len(dados["habilit"]):
        hab = dados["habilit"][
            ["codcur", "codhab", "nomhab", "perhab"]
        ].drop_duplicates(["codcur", "codhab"])
        coorte = coorte.merge(hab, on=["codcur", "codhab"], how="left")
    if "tipoingresso" in dados and len(dados["tipoingresso"]):
        ti = dados["tipoingresso"][["tiping", "tipingxmlmec"]].drop_duplicates(
            "tiping"
        )
        ti = ti.rename(
            columns={"tiping": "_tiping", "tipingxmlmec": "modalidade_ingresso_desc"}
        )
        coorte = coorte.merge(
            ti, left_on="tiping", right_on="_tiping", how="left"
        ).drop(columns=["_tiping"])
    return coorte.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Vínculo (point-in-time) e trancamento de curso
# ---------------------------------------------------------------------------
def _snapshot_vinculo(
    histprog: pd.DataFrame | None,
    eventos: pd.DataFrame,
    cutoff_col: str,
) -> pd.DataFrame:
    """Último ``stapgm``/``motstapgm`` por ``_row_id`` com ``dtaoco <= cutoff``."""
    cols = ["_row_id", "stapgm_pit", "motstapgm_pit"]
    if histprog is None or not len(histprog):
        return pd.DataFrame(columns=cols)
    h = histprog[["codpes", "codpgm", "dtaoco", "stapgm", "motstapgm"]].copy()
    h = h.dropna(subset=["dtaoco"])
    h["stapgm"] = h["stapgm"].astype(str).str.strip()
    h["motstapgm"] = h["motstapgm"].astype(str).str.strip()
    ev = eventos[["_row_id", "codpes", "codpgm", cutoff_col]].copy()
    m = ev.merge(h, on=["codpes", "codpgm"], how="left")
    m = m[m["dtaoco"].notna() & (m["dtaoco"] <= m[cutoff_col])]
    if not len(m):
        return pd.DataFrame(columns=cols)
    m = m.sort_values("dtaoco").groupby("_row_id", sort=False).tail(1)
    return m[["_row_id", "stapgm", "motstapgm"]].rename(
        columns={"stapgm": "stapgm_pit", "motstapgm": "motstapgm_pit"}
    )


def _trancou_curso(
    histprog: pd.DataFrame | None, eventos: pd.DataFrame, cutoff_col: str
) -> pd.Series:
    """``_row_id`` → 1/0: houve ``stapgm='T'`` em algum momento ≤ cutoff."""
    if histprog is None or not len(histprog):
        return pd.Series(dtype=int)
    h = histprog[["codpes", "codpgm", "dtaoco", "stapgm"]].dropna(subset=["dtaoco"])
    h = h[h["stapgm"].astype(str).str.strip().eq("T")]
    if not len(h):
        return pd.Series(dtype=int)
    ev = eventos[["_row_id", "codpes", "codpgm", cutoff_col]].copy()
    m = ev.merge(h, on=["codpes", "codpgm"], how="inner")
    m = m[m["dtaoco"] <= m[cutoff_col]]
    return m.groupby("_row_id").size().gt(0).astype(int)


def _label_situacao(stapgm: str, motstapgm: str) -> str:
    """Rótulo humano da situação do vínculo no snapshot.

    ``E`` (encerrado) é refinado por ``motstapgm``: conclusão → ``formado``;
    qualquer outro motivo → ``evadido`` (ex.: cancelamento, sem frequência,
    transferência).
    """
    if stapgm in (None, "", "nan"):
        return "sem_registro"
    if stapgm in STAPGM_ATIVO:
        return "ativo"
    if stapgm == "T":
        return "trancado"
    if stapgm == "S":
        return "suspenso"
    if stapgm == "E":
        return "formado" if "conclus" in motstapgm.lower() else "evadido"
    return STAPGM_LABELS.get(stapgm, "outro")


# ---------------------------------------------------------------------------
# Notas / contagens (point-in-time)
# ---------------------------------------------------------------------------
def _preparar_hist_notas(
    hist_aluno: pd.DataFrame, disciplina: pd.DataFrame
) -> pd.DataFrame:
    """Normaliza a HISTESCOLARGR com notas e adiciona créditos da disciplina."""
    h = hist_aluno.copy()
    h = h[h["codpes"].notna()].copy()
    h["codpes"] = h["codpes"].astype(int)
    h["codpgm"] = h["codpgm"].astype(int)
    h["coddis"] = h["coddis"].astype(str).str.strip().str.upper()
    h["ano_sem"] = pd.to_numeric(h["codtur"].astype(str).str[:5], errors="coerce")
    h["rstfim"] = h["rstfim"].astype(str).str.strip().replace({"nan": "", "None": ""})
    h["notfim"] = pd.to_numeric(h["notfim"], errors="coerce")
    for c in ("dtacrihst", "dtaultalt"):
        h[c] = pd.to_datetime(h[c], errors="coerce")
    d = disciplina.copy()
    d["coddis"] = d["coddis"].astype(str).str.strip().str.upper()
    d["creditos"] = pd.to_numeric(d["creaul"], errors="coerce").fillna(0) + pd.to_numeric(
        d["cretrb"], errors="coerce"
    ).fillna(0)
    d = d[["coddis", "verdis", "creditos"]].drop_duplicates(["coddis", "verdis"])
    h = h.merge(d, on=["coddis", "verdis"], how="left")
    h["creditos"] = h["creditos"].fillna(0)
    return h


def _agregar_notas(
    hist: pd.DataFrame, eventos: pd.DataFrame, cutoff_col: str
) -> pd.DataFrame:
    """Consolida métricas acadêmicas por ``_row_id`` até o ``cutoff``.

    Só entram registros **consolidados** point-in-time (``dtaultalt <= cutoff``).
    """
    cols = [
        "_row_id",
        "media_simples",
        "media_ponderada",
        "qtd_disc_cursadas",
        "qtd_aprovacoes",
        "qtd_tranc_disc",
        "qtd_sem_tranc",
        "qtd_reprov_disc",
        "qtd_sem_reprov",
    ]
    if not len(hist):
        return pd.DataFrame(columns=cols)
    ev = eventos[["_row_id", "codpes", "codpgm", cutoff_col]].copy()
    m = ev.merge(hist, on=["codpes", "codpgm"], how="inner")
    m = m[m["dtaultalt"].notna() & (m["dtaultalt"] <= m[cutoff_col])]
    if not len(m):
        return pd.DataFrame(columns=cols)

    cursou = m["rstfim"].ne("")
    aprov = m["rstfim"].isin(RSTFM_APROVACAO)
    tranc = m["rstfim"].eq("T")
    reprov = m["rstfim"].isin(RSTFM_REPROVACAO)

    m["_dis_cursou"] = m["coddis"].where(cursou)
    m["_dis_aprov"] = m["coddis"].where(aprov)
    m["_dis_tranc"] = m["coddis"].where(tranc)
    m["_dis_reprov"] = m["coddis"].where(reprov)
    m["_sem_tranc"] = m["ano_sem"].where(tranc)
    m["_sem_reprov"] = m["ano_sem"].where(reprov)
    m["_cred"] = m["creditos"].where(m["notfim"].notna())
    m["_nota_cred"] = m["notfim"] * m["_cred"]

    g = m.groupby("_row_id").agg(
        media_simples=("notfim", "mean"),
        soma_nota_cred=("_nota_cred", "sum"),
        soma_cred=("_cred", "sum"),
        qtd_disc_cursadas=("_dis_cursou", "nunique"),
        qtd_aprovacoes=("_dis_aprov", "nunique"),
        qtd_tranc_disc=("_dis_tranc", "nunique"),
        qtd_sem_tranc=("_sem_tranc", "nunique"),
        qtd_reprov_disc=("_dis_reprov", "nunique"),
        qtd_sem_reprov=("_sem_reprov", "nunique"),
    )
    g["media_ponderada"] = g["soma_nota_cred"] / g["soma_cred"].where(
        g["soma_cred"] > 0
    )
    g = g.drop(columns=["soma_nota_cred", "soma_cred"]).reset_index()
    for c in ("media_simples", "media_ponderada"):
        g[c] = g[c].round(2)
    return g


# ---------------------------------------------------------------------------
# Socioeconômicas (fallback)
# ---------------------------------------------------------------------------
def _raca_cor(dados: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """``codpes`` → ``raca_cor`` via COMPLPESSOA/RACACOR (fallback FUVEST)."""
    cp = dados.get("complpessoa")
    rc = dados.get("racacor")
    if cp is None or not len(cp) or rc is None or not len(rc):
        return pd.DataFrame(columns=["codpes", "raca_cor"])
    m = cp[["codpes", "codraccor"]].merge(rc, on="codraccor", how="left")
    m = m.rename(columns={"dscraccor": "raca_cor"})
    m = m[["codpes", "raca_cor"]].drop_duplicates("codpes")
    m["codpes"] = m["codpes"].astype(int)
    return m


# ---------------------------------------------------------------------------
# Montagem
# ---------------------------------------------------------------------------
def montar_dataset_ingressantes_evasao(
    cfg: IngressantesEvasaoConfig, dados: dict[str, pd.DataFrame] | None = None
) -> pd.DataFrame:
    """Monta o DataFrame final (já anonimizado) de ingressantes/evasão."""
    if dados is None:
        dados = carregar_dados_evasao(cfg)
    dta_atual = _dta_atual(cfg)

    coorte = montar_coorte(cfg, dados)
    if not len(coorte):
        return pd.DataFrame()
    # IDs determinísticos: ordena por codpes antes de numerar.
    coorte = coorte.sort_values(["codpes", "codcur", "codhab", "codpgm"]).reset_index(
        drop=True
    )
    coorte["_row_id"] = np.arange(len(coorte))
    coorte["dta_atual"] = dta_atual

    hp = dados.get("histprog_unidade")
    # --- Vínculo (1º ano e atual).
    for sufixo, cutoff in (("1ano", "dta_fim_1ano"), ("atual", "dta_atual")):
        snap = _snapshot_vinculo(hp, coorte, cutoff)
        if len(snap):
            coorte = coorte.merge(snap, on="_row_id", how="left")
        else:
            coorte["stapgm_pit"] = pd.NA
            coorte["motstapgm_pit"] = pd.NA
        coorte = coorte.rename(
            columns={
                "stapgm_pit": f"situacao_{sufixo}_stapgm",
                "motstapgm_pit": f"motivo_{sufixo}",
            }
        )
        coorte[f"situacao_{sufixo}_stapgm"] = coorte[
            f"situacao_{sufixo}_stapgm"
        ].fillna("")
        coorte[f"situacao_{sufixo}_label"] = [
            _label_situacao(s, mo)
            for s, mo in zip(
                coorte[f"situacao_{sufixo}_stapgm"],
                coorte[f"motivo_{sufixo}"].fillna(""),
                strict=True,
            )
        ]
        tr = _trancou_curso(hp, coorte, cutoff)
        coorte[f"trancou_curso_{sufixo}"] = (
            coorte["_row_id"].map(tr).fillna(0).astype(int)
        )
        # formado: colação (do programa, qualquer habilitação) até o cutoff OU
        # encerramento por conclusão.
        concl = (
            coorte[f"situacao_{sufixo}_label"].eq("formado")
        ) | (
            coorte["dtaclcgru_prog"].notna()
            & (coorte["dtaclcgru_prog"] <= coorte[cutoff])
        )
        coorte[f"formado_{sufixo}"] = concl.astype(int)

    # --- Notas/contagens.
    hist = _preparar_hist_notas(dados["hist_aluno"], dados["disciplina"])
    metricas = (
        "media_simples",
        "media_ponderada",
        "qtd_disc_cursadas",
        "qtd_aprovacoes",
        "qtd_tranc_disc",
        "qtd_sem_tranc",
        "qtd_reprov_disc",
        "qtd_sem_reprov",
    )
    for sufixo, cutoff in (("1ano", "dta_fim_1ano"), ("atual", "dta_atual")):
        agg = _agregar_notas(hist, coorte, cutoff)
        if len(agg):
            agg = agg.rename(
                columns={c: f"{c}_{sufixo}" for c in agg.columns if c != "_row_id"}
            )
            coorte = coorte.merge(agg, on="_row_id", how="left")
        for c in metricas:
            if f"{c}_{sufixo}" not in coorte.columns:
                coorte[f"{c}_{sufixo}"] = np.nan
        # Contagens inteiras (NaN onde não há registro).
        for c in metricas[2:]:
            coorte[f"{c}_{sufixo}"] = coorte[f"{c}_{sufixo}"].astype("Float64")

    # --- Socioeconômicas (fallback documentado).
    raca = _raca_cor(dados)
    if len(raca):
        coorte = coorte.merge(raca, on="codpes", how="left")
    else:
        coorte["raca_cor"] = pd.NA
    coorte["renda_familiar_faixa"] = pd.NA
    coorte["num_moradores"] = pd.NA
    coorte["renda_per_capita_faixa"] = pd.NA
    coorte["tipo_escola_em"] = pd.NA
    coorte["codqtn_usado"] = pd.NA
    coorte["tem_questionario"] = 0

    # --- Referências de semestre.
    coorte["ano_sem_ref_1ano"] = coorte["ano_sem_fim_1ano"]
    coorte["ano_sem_ref_atual"] = _sem_de_data(dta_atual)

    # --- Anonimização + seleção/ordenação de colunas.
    mapa: dict[int, str] = {}
    contador = [0]
    coorte = _anonimizar_alunos(coorte, mapa, contador)
    out = _selecionar_saida(cfg, coorte)
    return out


COLUNAS_SAIDA: list[str] = [
    "id_aluno",
    "codpgm",
    "qtd_habilitacoes_programa",
    "ano_ingresso",
    "semestre_ingresso",
    "ano_sem_ingresso",
    "unidade",
    "codcur",
    "nomcur",
    "codhab",
    "nomhab",
    "periodo_curso",
    "modalidade_ingresso",
    "modalidade_ingresso_desc",
    "renda_familiar_faixa",
    "num_moradores",
    "renda_per_capita_faixa",
    "tipo_escola_em",
    "raca_cor",
    "codqtn_usado",
    "tem_questionario",
    "situacao_1ano_stapgm",
    "situacao_1ano_label",
    "situacao_atual_stapgm",
    "situacao_atual_label",
    "formado_1ano",
    "formado_atual",
    "ano_sem_ref_1ano",
    "ano_sem_ref_atual",
    "media_simples_1ano",
    "media_ponderada_1ano",
    "media_simples_atual",
    "media_ponderada_atual",
    "qtd_disc_cursadas_1ano",
    "qtd_disc_cursadas_atual",
    "qtd_aprovacoes_1ano",
    "qtd_aprovacoes_atual",
    "qtd_tranc_disc_1ano",
    "qtd_tranc_disc_atual",
    "qtd_sem_tranc_1ano",
    "qtd_sem_tranc_atual",
    "trancou_curso_1ano",
    "trancou_curso_atual",
    "qtd_reprov_disc_1ano",
    "qtd_reprov_disc_atual",
    "qtd_sem_reprov_1ano",
    "qtd_sem_reprov_atual",
]


def _selecionar_saida(
    cfg: IngressantesEvasaoConfig, coorte: pd.DataFrame
) -> pd.DataFrame:
    """Monta o CSV final, com ``unidade`` constante e ordem fixa de colunas."""
    out = coorte.copy()
    out["unidade"] = f"{cfg.codundclg} - IME"
    out["modalidade_ingresso"] = out.get("tiping")
    pc = out.get("perhab")
    out["periodo_curso"] = (
        pc.astype("string").str.capitalize() if pc is not None else pd.NA
    )
    for c in COLUNAS_SAIDA:
        if c not in out.columns:
            out[c] = pd.NA
    out = out[COLUNAS_SAIDA]
    out["codpgm"] = out["codpgm"].astype("Int64")
    # Ordenação estável e legível.
    out = out.sort_values(
        ["ano_ingresso", "semestre_ingresso", "codcur", "codhab", "id_aluno"]
    ).reset_index(drop=True)
    return out


def gerar(
    cfg: IngressantesEvasaoConfig, forcar: bool = False
) -> pd.DataFrame:
    """Carrega o cache, monta o dataset e grava o CSV anonimizado."""
    dados = carregar_dados_evasao(cfg, forcar=forcar)
    out = montar_dataset_ingressantes_evasao(cfg, dados)
    cfg.saida.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(cfg.saida, index=False, encoding="utf-8")
    print(f"Gravado: {cfg.saida} ({len(out)} linhas, {len(out.columns)} colunas)")
    return out
