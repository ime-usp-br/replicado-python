"""Gera o dataset de turmas de ingressantes (1S, 2010-2026) com a feature
``calouros_esperados_ajustado = max(0, lag3_calouros_fill - n_cal_em_diad)``.

Roda sobre o cache local (temp/cache_maquina_tempo), sem acesso ao banco.

Uso:
    poetry run python scripts/gerar_dataset_calouros.py
    (neste ambiente sem python local: docker run --rm -v $PWD:/repo --entrypoint ""
        argus:latest python /repo/scripts/gerar_dataset_calouros.py)

Saída: temp/dataset_calouros_feature.csv
Colunas: ano, ano_sem, coddis, codtur, sufixo, estmtr, n_cal_em_diad,
         lag3_calouros_fill, calouros_esperados_ajustado, nummtr_max, delta

Definições (ver metadata/relatorio_ingressantes.md):
  - Dia D (dta_corte) = dtainitur - 5d
  - estmtr       = HIST (dtacrihst <= dta_corte), sem filtro de stamtr
  - calouro      = aluno com HABILPROGGR.dtaing no ano da turma
  - n_cal_em_diad= calouros com dtacrihst <= dta_corte na turma (já no estmtr)
  - n_cal_tot    = calouros da coorte na turma (registros <= 21d) — só interno,
                   nunca vira coluna (vazamento)
  - lag3         = média dos até 3 semestres anteriores da MESMA linhagem
                   (coddis, sufixo), shift(1) => sem vazamento
  - fill         = se lag==0, média do lag das turmas do mesmo (ano_sem, sufixo)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CACHE = BASE / "temp/cache_maquina_tempo"
SAIDA = BASE / "temp/dataset_calouros_feature.csv"

PREFIXOS = ("45", "MAC", "MAE", "MAT", "MAP", "MPM")
DIAS_CORTE = 5
DIAS_PICO = (0, 7, 11, 14, 21)
ANOS = list(range(2010, 2027))


def norm(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    if "coddis" in d.columns:
        d["coddis"] = d["coddis"].astype(str).str.strip().str.upper()
    if "codtur" in d.columns:
        d["codtur"] = d["codtur"].astype(str).str.strip()
    return d


def _pref(coddis: str) -> bool:
    return any(coddis.startswith(p) for p in PREFIXOS)


def main() -> None:
    turmas = norm(pd.read_pickle(CACHE / "turmagr_full.pkl"))
    grade = norm(pd.read_pickle(CACHE / "aux_grade_45.pkl"))
    din = norm(pd.read_pickle(CACHE / "aux_habilprog_45.pkl"))
    din["dtaing"] = pd.to_datetime(din["dtaing"], errors="coerce")

    # escopo: 1S, disciplinas de ingresso (numsemidl==1 & O em qualquer currículo)
    t = turmas.copy()
    t = t[t["codtur"].str.match(r"^20\d{5}$", na=False)].copy()
    t["ano"] = t["codtur"].str[:4].astype(int)
    t["sufixo"] = t["codtur"].str[-2:].astype(int)
    t["ano_sem"] = t["ano"] * 10 + t["codtur"].str[4].astype(int)
    t = t[
        (t["ano_sem"] % 10 == 1)
        & (t["sufixo"] >= 40)
        & t["coddis"].map(_pref)
        & (t["tipmtr"].isin(["N", None]) | t["tipmtr"].isna())
    ].copy()
    t["dtainitur"] = pd.to_datetime(t["dtainitur"], errors="coerce")
    t["dta_corte"] = t["dtainitur"] - pd.Timedelta(days=DIAS_CORTE)
    t = t[t["dtainitur"].notna()]
    g = grade.copy()
    g["numsemidl"] = pd.to_numeric(g["numsemidl"], errors="coerce")
    ing_disc = set(g[(g["numsemidl"] == 1) & (g["tipobg"] == "O")]["coddis"].unique())
    t = t[t["coddis"].isin(ing_disc)]

    frames = []
    for ano in ANOS:
        f = CACHE / f"histescolar_{ano}.pkl"
        if not f.exists():
            continue
        hi = norm(pd.read_pickle(f))
        tt = t[t["ano"] == ano].copy()
        if not len(tt):
            continue

        # estmtr + nummtr_max (mesmo pipeline do dataset_alocacao)
        h = hi[["coddis", "codtur", "dtacrihst", "stamtr", "dtaultalt"]].merge(
            tt[["coddis", "codtur", "dtainitur", "dta_corte"]],
            on=["coddis", "codtur"],
            how="inner",
        )
        h["dtacrihst"] = pd.to_datetime(h["dtacrihst"], errors="coerce")
        h["dtaultalt"] = pd.to_datetime(h["dtaultalt"], errors="coerce")
        h = h.dropna(subset=["dtacrihst"])
        est = (
            h[h["dtacrihst"] <= h["dta_corte"]]
            .groupby(["coddis", "codtur"])
            .size()
            .rename("estmtr")
            .reset_index()
        )
        h["cri_d"] = (h["dtacrihst"] - h["dtainitur"]).dt.days
        excl = h["stamtr"].isin(["E", "R"])
        h["exc_d"] = (h["dtaultalt"] - h["dtainitur"]).dt.days.where(excl)
        out = tt[["coddis", "codtur"]].copy()
        cols = []
        for d in DIAS_PICO:
            cri = h[h["cri_d"] <= d].groupby(["coddis", "codtur"]).size()
            exc_ate = (
                h[h["exc_d"].notna() & (h["exc_d"] <= d)]
                .groupby(["coddis", "codtur"])
                .size()
            )
            col = pd.DataFrame({"cri": cri, "exc": exc_ate}).fillna(0)
            out[f"ocup_d{d:+d}"] = (
                (col["cri"] - col["exc"])
                .reindex(
                    pd.MultiIndex.from_frame(out[["coddis", "codtur"]]), fill_value=0
                )
                .astype(int)
                .values
            )
            if d >= 0:
                cols.append(f"ocup_d{d:+d}")
        out["nummtr_max"] = out[cols].max(axis=1).astype(int)

        # calouros da coorte: totais e os já no Dia D
        j = hi[["codpes", "coddis", "codtur", "dtacrihst"]].merge(
            tt[["coddis", "codtur", "dta_corte"]], on=["coddis", "codtur"], how="inner"
        )
        j["dtacrihst"] = pd.to_datetime(j["dtacrihst"], errors="coerce")
        j = j[j["dtacrihst"] <= j["dta_corte"] + pd.Timedelta(days=21)]
        j = j.merge(din[["codpes", "dtaing"]].drop_duplicates("codpes"), on="codpes", how="left")
        j["dtaing"] = pd.to_datetime(j["dtaing"], errors="coerce")
        j = j[j["dtaing"].dt.year == ano].copy()
        cal_em = j[j["dtacrihst"] <= j["dta_corte"]]
        n_em = (
            cal_em.groupby(["coddis", "codtur"])["codpes"].nunique().rename("n_cal_em_diad")
        )
        n_tot = j.groupby(["coddis", "codtur"])["codpes"].nunique().rename("n_cal_tot")

        frame = tt[["ano", "ano_sem", "coddis", "codtur", "sufixo"]].merge(
            est, on=["coddis", "codtur"], how="left"
        ).fillna({"estmtr": 0})
        frame = frame.merge(out[["coddis", "codtur", "nummtr_max"]], on=["coddis", "codtur"])
        frame = frame.merge(n_em.reset_index(), on=["coddis", "codtur"], how="left")
        frame = frame.merge(n_tot.reset_index(), on=["coddis", "codtur"], how="left")
        frames.append(frame)

    df = pd.concat(frames, ignore_index=True)
    df = df.fillna({"estmtr": 0, "n_cal_em_diad": 0, "n_cal_tot": 0})
    df = df.astype({"estmtr": int, "nummtr_max": int, "n_cal_em_diad": int, "n_cal_tot": int})
    df["delta"] = df["nummtr_max"] - df["estmtr"]

    # lag3 da coorte por linhagem (shift 1 => sem vazamento) + fill por sufixo
    df = df.sort_values(["coddis", "sufixo", "ano_sem"]).reset_index(drop=True)
    lag = df.groupby(["coddis", "sufixo"])["n_cal_tot"].transform(
        lambda s: s.shift(1).rolling(3, min_periods=1).mean()
    )
    # NaN = primeira ocorrência da linhagem (sem histórico) => trata como 0
    lag0 = lag.fillna(0)
    lag_pos = lag0.where(lag0 > 0)
    med_suf = lag_pos.groupby([df["ano_sem"], df["sufixo"]]).transform("mean")
    lag_fill = np.where(lag0.round() == 0, med_suf.fillna(0), lag0)
    df["lag3_calouros_fill"] = pd.Series(lag_fill, index=df.index).fillna(0).round(2)
    df["calouros_esperados_ajustado"] = np.maximum(
        0, pd.Series(np.round(lag_fill), index=df.index).fillna(0).astype(int) - df["n_cal_em_diad"]
    ).astype(int)

    out = df[
        ["ano", "ano_sem", "coddis", "codtur", "sufixo", "estmtr",
         "n_cal_em_diad", "lag3_calouros_fill", "calouros_esperados_ajustado",
         "nummtr_max", "delta"]
    ].sort_values(["ano_sem", "coddis", "sufixo"]).reset_index(drop=True)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(SAIDA, index=False)
    print(f"OK: {SAIDA} ({len(out)} linhas, {len(out['coddis'].unique())} disciplinas)")
    print(out.head(8).to_string(index=False))


if __name__ == "__main__":
    main()