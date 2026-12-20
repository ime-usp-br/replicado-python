"""Spike de descoberta do questionário socioeconômico da FUVEST.

Objetivo (Tarefa 1 do plano de ingressantes/evasão): mapear, para os anos
2018-2025, quais ``codqtn`` de ``QUESTIONARIO`` estão vigentes e, dentro de
cada um, quais ``codqst``/``numatnqst`` codificam **renda familiar**, **número
de moradores**, **tipo de escola no Ensino Médio** e **raça/cor**.

O script é **defensivo**: as quatro tabelas
(``QUESTIONARIO``/``QUESTOESPESQUISA``/``ALTERNATIVAQUESTAO``/``RESPOSTASQUESTAO``)
não existem em toda réplica do Replicado. Se estiverem ausentes, o script
registra o status no relatório e **não** falha — o gate do plano passa a ser
"fonte indisponível".

Requer túnel SSH ativo (ver ``.env`` / ``AGENTS.md``). Se der *connection
timed out*, peça ao usuário para reiniciar o túnel.

Uso:
    poetry run python scripts/inspecionar_questionario_fuvest.py
    poetry run python scripts/inspecionar_questionario_fuvest.py --anos 2018 2025

Saídas:
    temp/questionario_fuvest_map.csv   — dump (codqtn × codqst × numatnqst)
    metadata/questionario_fuvest_map.md — leitura humana + veredito do gate
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parent.parent))

from replicado.connection import DB  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
SAIDA_CSV = BASE / "temp/questionario_fuvest_map.csv"
SAIDA_MD = BASE / "metadata/questionario_fuvest_map.md"

# Palavras-chave (case/acento-insensíveis) usadas para sinalizar candidatos a
# cada variável de interesse no texto das questões.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "renda": ("renda", "salario", "salário", "salario", "remuner"),
    "moradores": ("morador", "pessoa", "resid", "família", "familia", "compos"),
    "escola_em": ("escola", "ensino medio", "ensino médio", "colegio", "colégio"),
    "raca_cor": ("raça", "raca", "cor", "etnia"),
}


def _normalizar(texto: Any) -> str:
    """Minúsculas sem acento, para casar palavras-chave de forma robusta."""
    if texto is None:
        return ""
    t = str(texto).strip().lower()
    trocas = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçñ", "aaaaaeeeeiiiiooooouuuucn")
    return t.translate(trocas)


def _tabela_existe(nome: str) -> bool:
    row = DB.fetch(
        "SELECT COUNT(*) AS n FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = :t",
        {"t": nome},
    )
    return bool(row and int(row["n"]) > 0)


def _coletar_questionarios(ano_ini: int, ano_fim: int) -> pd.DataFrame:
    q = (
        "SELECT codqtn, nompsq, dscpsq, staati, dtainiqtn, dtafimqtn "
        "FROM QUESTIONARIO ORDER BY codqtn"
    )
    df = pd.DataFrame(DB.fetch_all(q))
    if not len(df):
        return df
    for c in ("dtainiqtn", "dtafimqtn"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    ini = pd.Timestamp(year=ano_ini, month=1, day=1)
    fim = pd.Timestamp(year=ano_fim, month=12, day=31)
    # Mantém questionários que se sobrepõem à janela de interesse OU cuja
    # vigência é desconhecida (útil para rastrear versões).
    mask = (
        df["dtainiqtn"].isna()
        | df["dtafimqtn"].isna()
        | ((df["dtainiqtn"] <= fim) & (df["dtafimqtn"] >= ini))
    )
    return df[mask].reset_index(drop=True)


def _coletar_detalhes(codqtn: list[Any]) -> pd.DataFrame:
    if not codqtn:
        return pd.DataFrame(
            columns=[
                "codqtn",
                "codqst",
                "dscqst",
                "numatnqst",
                "dscatn",
                "qtdptosoceco",
            ]
        )
    ids = ",".join(str(int(x)) for x in codqtn)
    q = (
        "SELECT Q.codqtn, Q.codqst, Q.dscqst, A.numatnqst, A.dscatn, "
        "       A.qtdptosoceco "
        "FROM QUESTOESPESQUISA Q "
        "LEFT JOIN ALTERNATIVAQUESTAO A "
        "  ON Q.codqtn = A.codqtn AND Q.codqst = A.codqst "
        f"WHERE Q.codqtn IN ({ids}) "
        "ORDER BY Q.codqtn, Q.codqst, A.numatnqst"
    )
    return pd.DataFrame(DB.fetch_all(q))


def _candidatos(df: pd.DataFrame) -> pd.DataFrame:
    """Marca, por questão, quais variáveis de interesse o texto sugere."""
    if not len(df):
        return df
    out = df.copy()
    txt = out["dscqst"].map(_normalizar)
    for var, kws in KEYWORDS.items():
        out[f"cand_{var}"] = txt.map(lambda s, kws=kws: int(any(k in s for k in kws)))
    return out


def _escrever_md(
    status: dict[str, bool],
    df: pd.DataFrame,
    ano_ini: int,
    ano_fim: int,
) -> None:
    faltando = [t for t, ok in status.items() if not ok]
    linhas = [
        "# Mapa do questionário socioeconômico FUVEST (graduação)",
        "",
        f"Gerado em {datetime.now(timezone.utc).isoformat()} — janela "
        f"{ano_ini}-{ano_fim}.",
        "",
        "Script: `scripts/inspecionar_questionario_fuvest.py`.",
        "",
        "## Status das tabelas",
        "",
        "| Tabela | Disponível |",
        "| --- | --- |",
    ]
    for tabela, ok in status.items():
        linhas.append(f"| `{tabela}` | {'sim' if ok else 'NÃO'} |")
    linhas.append("")

    if faltando:
        linhas += [
            "## Veredito do gate",
            "",
            "**Fonte indisponível nesta réplica.** As tabelas "
            + ", ".join(f"`{t}`" for t in faltando)
            + " não existem no banco `replicado` acessível por esta conexão. "
            "Consequências para o CSV de ingressantes/evasão:",
            "",
            "- `renda_familiar_faixa`, `num_moradores`, `renda_per_capita_faixa` "
            "e `tipo_escola_em`: **sem fonte** → saem vazias, com "
            "`tem_questionario=0`.",
            "- `raca_cor`: usada a **fonte alternativa** documentada — "
            "`COMPLPESSOA.codraccor` → `RACACOR.dscraccor`.",
            "- `codqtn_usado`: vazio (nenhum questionário aplicável).",
            "",
            "Para habilitar as variáveis FUVEST é preciso uma conexão/catálogo "
            "que exponha as quatro tabelas (hoje indisponíveis: "
            "`INFORMATION_SCHEMA.TABLES` não as lista e "
            "`PROGRAMAGR.rpaqtnfuv` é 100% nulo no escopo IME).",
            "",
        ]
    elif len(df):
        linhas += [
            "## Candidatos encontrados",
            "",
            "Colunas `cand_*` marcam questões cujo texto casa palavras-chave de "
            "renda, moradores, escola no EM e raça/cor. Confirme manualmente o "
            "`codqst`/`numatnqst` definitivo antes de usar como feature.",
            "",
        ]
        for var in KEYWORDS:
            col = f"cand_{var}"
            if col in df.columns:
                sub = df[df[col] == 1]
                codigos = sorted(set(sub["codqst"].dropna().tolist()))
                linhas.append(f"- **{var}**: codqst candidatos = {codigos}")
        linhas.append("")
        linhas.append("Dump completo: `temp/questionario_fuvest_map.csv`.")
        linhas.append("")
    else:
        linhas += [
            "## Veredito do gate",
            "",
            "Nenhum questionário vigente na janela — ver dump.",
            "",
        ]

    SAIDA_MD.parent.mkdir(parents=True, exist_ok=True)
    SAIDA_MD.write_text("\n".join(linhas), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--anos", nargs=2, type=int, default=[2018, 2025])
    ap.add_argument("--saida", type=Path, default=SAIDA_CSV)
    args = ap.parse_args(argv)
    ano_ini, ano_fim = args.anos

    tabelas = [
        "QUESTIONARIO",
        "QUESTOESPESQUISA",
        "ALTERNATIVAQUESTAO",
        "RESPOSTASQUESTAO",
    ]
    status: dict[str, bool] = {}
    for t in tabelas:
        try:
            status[t] = _tabela_existe(t)
        except Exception as e:  # noqa: BLE001 - reporta e segue
            print(f"[erro] verificação de {t}: {e}", file=sys.stderr)
            status[t] = False

    detalhes = pd.DataFrame()
    if status["QUESTIONARIO"] and status["QUESTOESPESQUISA"]:
        try:
            quest = _coletar_questionarios(ano_ini, ano_fim)
            detalhes = _coletar_detalhes(quest["codqtn"].tolist())
            if len(quest):
                detalhes = detalhes.merge(
                    quest[["codqtn", "nompsq", "dtainiqtn", "dtafimqtn"]],
                    on="codqtn",
                    how="left",
                )
            detalhes = _candidatos(detalhes)
        except Exception as e:  # noqa: BLE001
            print(f"[erro] coleta do questionário: {e}", file=sys.stderr)

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    if not len(detalhes):
        detalhes = pd.DataFrame(
            [
                {
                    "status": "INDISPONIVEL" if not all(status.values()) else "VAZIO",
                    "detalhe": (
                        "Tabelas do questionário FUVEST ausentes na réplica; "
                        "ver metadata/questionario_fuvest_map.md"
                    ),
                }
            ]
        )
    detalhes.to_csv(args.saida, index=False)
    _escrever_md(status, detalhes, ano_ini, ano_fim)

    print(f"Status das tabelas: {status}")
    print(f"Dump: {args.saida} ({len(detalhes)} linhas)")
    print(f"Relatório: {SAIDA_MD}")
    if not all(status.values()):
        print(
            "[gate] questionário FUVEST indisponível — usando fallback de raça "
            "(COMPLPESSOA/RACACOR); renda/escola vazias.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
