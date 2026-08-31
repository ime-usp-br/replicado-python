"""Investiga, no Replicado, se cada disciplina "nova" da lista
``temp/mapeamento_disciplinas_novas.csv`` substituiu outra disciplina.

Fontes de evidência (em ordem de força):
1. ``GRUPOEQUIVGR`` — equivalência formal por currículo (codeqv, codcrl):
   disciplinas do mesmo grupo no mesmo currículo são declaradas equivalentes.
2. ``EQUIVALENCIAGR`` — grupos de equivalência (codeqv): pares registrados.
3. Heurística de nomenclatura (preenche o CSV): fuzzy (token_sort + token_set
   com lógica de subconjunto) + créditos idênticos + dif de tokens ≤ 2 +
   estreia real no campo dentro de ±1 semestre do ``semestre_estreia`` — o
   padrão de renomeação/renumeração (ex.: MAP0322 -> MAC0322).
   Disciplinas antigas que apenas entraram na janela do dataset (estreia real
   muito anterior) não são consideradas "novas" e ficam em branco.

Saídas:
- ``temp/mapeamento_disciplinas_novas.csv`` (atualizado, com
  ``substituiu_qual_coddis`` preenchido onde houver equivalência formal).
- ``temp/mapeamento_substituicoes_detalhe.csv`` (quadro por disciplina).

Roda sobre cache; o banco só é consultado para GRUPOEQUIVGR/EQUIVALENCIAGR
(túnel SSH ativo obrigatório).
"""

import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd
from difflib import SequenceMatcher

from replicado.connection import DB

RAIZ = Path(__file__).resolve().parents[1]
CACHE = RAIZ / "temp" / "cache_maquina_tempo"
SAIDA = RAIZ / "temp" / "mapeamento_disciplinas_novas.csv"
DETALHE = RAIZ / "temp" / "mapeamento_substituicoes_detalhe.csv"

PREFIXOS_IME = ("45", "MAC", "MAE", "MAT", "MAP", "MPM")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", " ", s.lower())


def similar(a: str, b: str) -> float:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def tokens(s: str) -> list[str]:
    return norm(s).split()


def token_sort_ratio(a: str, b: str) -> float:
    sa = " ".join(sorted(tokens(a)))
    sb = " ".join(sorted(tokens(b)))
    return SequenceMatcher(None, sa, sb).ratio()


def token_set_ratio(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    inter = ta & tb
    if not inter:
        return token_sort_ratio(a, b)
    base = " ".join(sorted(inter))
    return max(
        SequenceMatcher(None, base, " ".join(sorted(tb))).ratio(),
        SequenceMatcher(None, base, " ".join(sorted(ta))).ratio(),
    )


ROMANOS = {"mdclxvi", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"}


def fuzzy(a: str, b: str):
    """Esquema fuzzy estilo WRatio, com lógica de subconjunto.

    Quando uma das disciplinas é (quase) subconjunto de tokens da outra
    (ex.: "Introdução à Topologia Algébrica e Diferencial" -> "... Algébrica"),
    o token_set é o score certo. Quando os tokens distintos são conteúdo
    substituído um-a-um (ex.: "dos Números" -> "dos Grafos"), o mínimo entre
    os dois métricas pune o falso positivo.
    """
    tsr = token_sort_ratio(a, b)
    tst = token_set_ratio(a, b)
    ta, tb = set(tokens(a)), set(tokens(b))
    subset = (not (ta - tb)) or (not (tb - ta))
    score = max(tsr, tst) if subset else min(tsr, tst)
    return score, subset


def fmt_ano_sem(v: int) -> str:
    return "%d%dS" % (v // 10, v % 10)


def main() -> int:
    novas = pd.read_csv(SAIDA)
    disc = pd.read_pickle(CACHE / "aux_disciplina_45.pkl")
    disc = disc.sort_values(["coddis", "verdis"]).drop_duplicates(
        "coddis", keep="last"
    )
    disc = disc.drop(columns=["verdis"])
    t = pd.read_pickle(CACHE / "turmagr_full.pkl")
    t["dtainitur"] = pd.to_datetime(t["dtainitur"], errors="coerce")
    t = t[t["dtainitur"].notna()]
    t["ano"] = t["dtainitur"].dt.year
    t["sem"] = (t["dtainitur"].dt.month > 6).astype(int) + 1
    t["ano_sem"] = t["ano"] * 10 + t["sem"]
    oferta = (
        t.groupby("coddis")
        .agg(estreia=("ano_sem", "min"), ultimo=("ano_sem", "max"), n_turmas=("codtur", "count"))
    )

    escopo = disc.coddis[disc.coddis.str.startswith(PREFIXOS_IME)].tolist()
    inlist = ",".join("'%s'" % c for c in escopo)

    eqv_grupo: dict[tuple, set] = {}
    for row in DB.fetch_all(
        "SELECT DISTINCT codeqv, codcrl, coddis FROM GRUPOEQUIVGR "
        "WHERE coddis IN (%s)" % inlist
    ):
        eqv_grupo.setdefault((row["codeqv"], row["codcrl"]), set()).add(row["coddis"])
    eqv_par: dict[int, set] = {}
    for row in DB.fetch_all(
        "SELECT DISTINCT codeqv, coddis FROM EQUIVALENCIAGR "
        "WHERE coddis IN (%s)" % inlist
    ):
        eqv_par.setdefault(row["codeqv"], set()).add(row["coddis"])

    res = []
    for _, r in novas.iterrows():
        x, deb = r["coddis"], r["semestre_estreia"]
        nom_x = disc.loc[disc.coddis == x, "nomdis"]
        nom_x = str(nom_x.iloc[0]) if len(nom_x) else ""
        cre_x = disc.loc[disc.coddis == x, ["creaul", "cretrb"]].iloc[0]

        pares = set()
        for (codeqv, codcrl), membros in eqv_grupo.items():
            if x in membros:
                pares |= membros - {x}
        for codeqv, membros in eqv_par.items():
            if x in membros:
                pares |= membros - {x}

        subs, evidencia, nom_antiga, score, gap = "", "", "", None, None
        if pares:
            subs = ";".join(sorted(pares))
            evidencia = "equivalencia_formal"
        elif x not in oferta.index or abs(oferta.loc[x, "estreia"] - deb) > 1:
            # Estreia real no campo muito distante do semestre_estreia do CSV:
            # a disciplina é antiga e apenas entrou na janela do dataset — não
            # "surgiu" naquele semestre, logo não substituiu nada.
            pass
        else:
            historico = oferta[(oferta.index != x) & (oferta["ultimo"] <= deb)]
            historico = historico[historico.index.str.startswith(PREFIXOS_IME)]
            melhores = []
            for y in historico.index:
                nm_y = disc.loc[disc.coddis == y, "nomdis"]
                if not len(nm_y):
                    continue
                cre_y = disc.loc[disc.coddis == y, ["creaul", "cretrb"]].iloc[0]
                if tuple(cre_y) != tuple(cre_x):
                    continue
                fz, _subset = fuzzy(nom_x, str(nm_y.iloc[0]))
                if fz < 0.90:
                    continue
                tok_x, tok_y = set(tokens(nom_x)), set(tokens(str(nm_y.iloc[0])))
                dx, dy = tok_x - tok_y, tok_y - tok_x
                if dx and dy and dx <= ROMANOS and dy <= ROMANOS:
                    # difere só pelo numeral romano (I vs II...): são
                    # disciplinas diferentes da mesma série
                    continue
                dif = max(len(dx), len(dy))
                if dif > 2:
                    continue
                melhores.append((fz, y, str(nm_y.iloc[0])))
            melhores.sort(key=lambda z: z[0], reverse=True)
            if melhores:
                fz, y, nom_y = melhores[0]
                evidencia = "nomenclatura"
                subs = y
                nom_antiga = nom_y
                score = round(fz, 3)
                gap = (
                    (deb // 10 - int(oferta.loc[y, "ultimo"]) // 10) * 2
                    + (deb % 10 - int(oferta.loc[y, "ultimo"]) % 10)
                )
        res.append(
            dict(
                semestre_estreia=deb,
                sem_tipo=r["sem_tipo"],
                coddis=x,
                substituiu_qual_coddis=subs,
                evidencia=evidencia,
                nomdis_nova=nom_x,
                nomdis_antiga=nom_antiga,
                score_nome=score,
                gap_semestres=gap,
                estreia_no_cache=fmt_ano_sem(oferta.loc[x, "estreia"]) if x in oferta.index else "",
                ultima_oferta=fmt_ano_sem(oferta.loc[x, "ultimo"]) if x in oferta.index else "",
            )
        )

    df = pd.DataFrame(res)
    colunas_novas = ["semestre_estreia", "sem_tipo", "coddis", "substituiu_qual_coddis"]
    colunas_detalhe = [
        "semestre_estreia", "sem_tipo", "coddis", "substituiu_qual_coddis",
        "evidencia", "nomdis_nova", "nomdis_antiga", "score_nome",
        "gap_semestres", "estreia_no_cache", "ultima_oferta",
    ]
    df[colunas_novas].to_csv(SAIDA, index=False)
    df[colunas_detalhe].to_csv(DETALHE, index=False)

    n_formal = (df.evidencia == "equivalencia_formal").sum()
    n_heur = (df.evidencia == "nomenclatura").sum()
    print(f"[ok] {len(df)} disciplinas novas")
    print(f"  equivalência formal no campo: {n_formal}")
    print(f"  substituição por nomenclatura: {n_heur}")
    print(f"  sem indício (genuinamente nova?): {(df.evidencia == '').sum()}")
    print(f"[ok] {SAIDA} e {DETALHE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())