"""Testes do dataset de ingressantes/evasão (fixtures sintéticas).

Cobrem os pontos críticos do plano: coorte 2018-2025, marco do 1º ano, snapshot
point-in-time do vínculo, contagens de notas/trancamentos/reprovações,
anonimização (sem ``codpes``, IDs estáveis e sem duplicatas), reingresso
``codpgm>=2`` e ausência de questionário FUVEST.
"""

from __future__ import annotations

import pandas as pd
import pytest

from replicado.ingressantes_evasao import (
    IngressantesEvasaoConfig,
    _fim_semestre,
    _label_situacao,
    _prox_semestre,
    _raca_cor,
    _sem_de_data,
    _snapshot_vinculo,
    montar_coorte,
    montar_dataset_ingressantes_evasao,
)


def _dados_base() -> dict[str, pd.DataFrame]:
    """Conjunto mínimo de tabelas do cache para exercitar o pipeline."""
    habilprog_programa = pd.DataFrame(
        [
            # A: ingressante 2020.1, codpgm 1.
            {
                "codpes": 1,
                "codpgm": 1,
                "tiping": "Vestibular",
                "dtaing": pd.Timestamp("2020-02-01"),
                "codcur": 45024,
                "codhab": 1,
                "dtaini": pd.Timestamp("2020-02-01"),
                "dtafim": pd.NaT,
                "dtaclcgru": pd.NaT,
            },
            # B: ingressante 2020.1, mesmo curso.
            {
                "codpes": 2,
                "codpgm": 1,
                "tiping": "Vestibular - SISU",
                "dtaing": pd.Timestamp("2020-02-05"),
                "codcur": 45024,
                "codhab": 1,
                "dtaini": pd.Timestamp("2020-02-05"),
                "dtafim": pd.NaT,
                "dtaclcgru": pd.NaT,
            },
            # C: reingresso (codpgm=2) em 2021.1 — troca de habilitação no meio
            # do curso (ênfase 104 adicionada depois). Deve virar UMA linha,
            # com a habilitação de ingresso (hab 4).
            {
                "codpes": 3,
                "codpgm": 2,
                "tiping": "Transf USP",
                "dtaing": pd.Timestamp("2021-03-01"),
                "codcur": 45070,
                "codhab": 4,
                "dtaini": pd.Timestamp("2021-03-01"),
                "dtafim": pd.NaT,
                "dtaclcgru": pd.NaT,
            },
            {
                "codpes": 3,
                "codpgm": 2,
                "tiping": "Transf USP",
                "dtaing": pd.Timestamp("2021-03-01"),
                "codcur": 45070,
                "codhab": 104,
                "dtaini": pd.Timestamp("2021-08-01"),
                "dtafim": pd.NaT,
                "dtaclcgru": pd.Timestamp("2024-01-10"),
            },
            # Fora da janela (2017): deve ser descartado.
            {
                "codpes": 4,
                "codpgm": 1,
                "tiping": "Vestibular",
                "dtaing": pd.Timestamp("2017-02-01"),
                "codcur": 45024,
                "codhab": 1,
                "dtaini": pd.Timestamp("2017-02-01"),
                "dtafim": pd.NaT,
                "dtaclcgru": pd.NaT,
            },
        ]
    )
    curso = pd.DataFrame(
        [
            {"codcur": 45024, "codclg": 45, "nomcur": "Matemática - Licenciatura"},
            {"codcur": 45070, "codclg": 45, "nomcur": "BMAC"},
        ]
    )
    habilit = pd.DataFrame(
        [
            {
                "codcur": 45024,
                "codhab": 1,
                "nomhab": "Matemática Licenciatura",
                "perhab": "diurno",
            },
            {
                "codcur": 45070,
                "codhab": 4,
                "nomhab": "BMAC",
                "perhab": "noturno",
            },
            {
                "codcur": 45070,
                "codhab": 104,
                "nomhab": "BMAC - ênfase",
                "perhab": "noturno",
            },
        ]
    )
    tipoingresso = pd.DataFrame(
        [
            {"tiping": "Vestibular", "tipingigl": "Entrance Exam", "tipingxmlmec": "Vestibular"},
            {"tiping": "Vestibular - SISU", "tipingigl": "Entrance Exam", "tipingxmlmec": "Enem"},
            {"tiping": "Transf USP", "tipingigl": "Transfer USP", "tipingxmlmec": "Vagas Remanescentes"},
        ]
    )
    # Vínculo: A ativo no fim do 1º ano; B trancou; C ainda ingressante.
    histprog = pd.DataFrame(
        [
            {"codpes": 1, "codpgm": 1, "dtaoco": pd.Timestamp("2020-03-01"), "stapgm": "H ", "motstapgm": "Ingressante para Regular"},
            {"codpes": 2, "codpgm": 1, "dtaoco": pd.Timestamp("2020-09-01"), "stapgm": "T ", "motstapgm": "Trancamento"},
            # Evento POSTERIOR ao marco do 1º ano (não deve vazar para o 1ano).
            {"codpes": 1, "codpgm": 1, "dtaoco": pd.Timestamp("2022-03-01"), "stapgm": "E ", "motstapgm": "Encerrado pelo motivo: Conclusão"},
        ]
    )
    hist_aluno = pd.DataFrame(
        [
            # A: MAT aprovada (nota 8, 4 créditos), FIS reprovada (nota 3, 2 créditos).
            {"codpes": 1, "codpgm": 1, "coddis": "MAT0111", "verdis": 1, "codtur": "2020101", "dtacrihst": pd.Timestamp("2020-02-10"), "stamtr": "M", "dtaultalt": pd.Timestamp("2020-07-01"), "rstfim": "A", "notfim": 8.0, "notfim2": None, "discrl": "O", "aplori": "W"},
            {"codpes": 1, "codpgm": 1, "coddis": "FIS0111", "verdis": 1, "codtur": "2020101", "dtacrihst": pd.Timestamp("2020-02-10"), "stamtr": "M", "dtaultalt": pd.Timestamp("2020-07-01"), "rstfim": "RN", "notfim": 3.0, "notfim2": None, "discrl": "O", "aplori": "W"},
            # B: trancamento de disciplina.
            {"codpes": 2, "codpgm": 1, "coddis": "MAT0111", "verdis": 1, "codtur": "2020101", "dtacrihst": pd.Timestamp("2020-02-10"), "stamtr": "M", "dtaultalt": pd.Timestamp("2020-07-01"), "rstfim": "T", "notfim": None, "notfim2": None, "discrl": "O", "aplori": "W"},
        ]
    )
    disciplina = pd.DataFrame(
        [
            {"coddis": "MAT0111", "verdis": 1, "creaul": 4, "cretrb": 0},
            {"coddis": "FIS0111", "verdis": 1, "creaul": 2, "cretrb": 0},
        ]
    )
    calend = pd.DataFrame(
        [
            {"anocld": 2020, "codclg": 45, "perref": "2S", "tipdtagrd": "Per Recup ", "dtainimax": pd.Timestamp("2020-12-15"), "dtafim": pd.Timestamp("2021-02-15"), "stacld": "A"},
            {"anocld": 2021, "codclg": 45, "perref": "2S", "tipdtagrd": "Per Recup ", "dtainimax": pd.Timestamp("2021-12-15"), "dtafim": pd.Timestamp("2022-02-15"), "stacld": "A"},
        ]
    )
    return {
        "habilprog_programa": habilprog_programa,
        "curso": curso,
        "habilit": habilit,
        "tipoingresso": tipoingresso,
        "histprog_unidade": histprog,
        "hist_aluno": hist_aluno,
        "disciplina": disciplina,
        "calend": calend,
        "turmas": pd.DataFrame(),
        "complpessoa": pd.DataFrame(
            [{"codpes": 1, "codraccor": 2}, {"codpes": 2, "codraccor": 5}, {"codpes": 3, "codraccor": 2}]
        ),
        "racacor": pd.DataFrame(
            [
                {"codraccor": 2, "dscraccor": "Branca"},
                {"codraccor": 5, "dscraccor": "Parda"},
            ]
        ),
    }


def _cfg(**over: object) -> IngressantesEvasaoConfig:
    base: dict = dict(
        codundclg=45,
        prefixos=("45", "MAC", "MAE", "MAT", "MAP", "MPM"),
        dta_atual=pd.Timestamp("2023-12-31"),
        ano_ing_min=2018,
        ano_ing_max=2025,
    )
    base.update(over)
    return IngressantesEvasaoConfig(**base)


def test_prox_semestre() -> None:
    assert _prox_semestre(20201) == 20202
    assert _prox_semestre(20202) == 20211


def test_sem_de_data() -> None:
    assert _sem_de_data(pd.Timestamp("2020-02-01")) == 20201
    assert _sem_de_data(pd.Timestamp("2020-08-01")) == 20202


def test_fim_semestre_fallback() -> None:
    fim = _fim_semestre(20202, {})
    assert fim == pd.Timestamp("2021-02-15")


def test_label_situacao() -> None:
    assert _label_situacao("H", "") == "ativo"
    assert _label_situacao("T", "") == "trancado"
    assert _label_situacao("S", "") == "suspenso"
    assert _label_situacao("E", "Encerrado o programa pelo motivo: Conclusão") == "formado"
    assert _label_situacao("E", "Cancelamento 0 crédito") == "evadido"
    assert _label_situacao("", "") == "sem_registro"


def test_montar_coorte_janela_dedup() -> None:
    cfg = _cfg()
    dados = _dados_base()
    coorte = montar_coorte(cfg, dados)
    # 2017 sai; 3 eventos ficam (A, B, C-reingresso).
    assert len(coorte) == 3
    assert set(coorte["codpes"]) == {1, 2, 3}
    # Reingresso codpgm>=2 preservado.
    assert (coorte["codpgm"] == 2).sum() == 1
    # Marco do 1º ano = fim do 2S de 2020 (CALENDGR).
    a = coorte[coorte["codpes"] == 1].iloc[0]
    assert a["ano_sem_fim_1ano"] == 20202
    assert a["dta_fim_1ano"] == pd.Timestamp("2021-02-15")
    # C teve 2 habilitações no mesmo programa → vira 1 linha, com a de ingresso.
    c = coorte[coorte["codpes"] == 3].iloc[0]
    assert c["codhab"] == 4
    assert c["qtd_habilitacoes_programa"] == 2


def test_snapshot_vinculo_pit() -> None:
    hist = _dados_base()["histprog_unidade"]
    eventos = pd.DataFrame(
        [{"_row_id": 0, "codpes": 1, "codpgm": 1, "cut": pd.Timestamp("2021-02-15")}]
    )
    snap = _snapshot_vinculo(hist, eventos, "cut")
    # Antes do marco: último é H (ativo). A conclusão de 2022 NÃO aparece.
    assert snap.iloc[0]["stapgm_pit"] == "H"


def test_montar_dataset_metricas_e_privacidade() -> None:
    cfg = _cfg()
    dados = _dados_base()
    out = montar_dataset_ingressantes_evasao(cfg, dados)

    assert len(out) == 3
    # Privacidade: nenhuma coluna de reidentificação direta.
    assert "codpes" not in out.columns
    assert not any("nome" in c or "email" in c for c in out.columns)
    # Sem duplicatas na chave do evento (um por PROGRAMA).
    assert not out.duplicated(["id_aluno", "codpgm"]).any()

    a = out[(out["codcur"] == 45024) & (out["periodo_curso"] == "Diurno")]
    a = a[a["situacao_1ano_label"] == "ativo"].iloc[0]
    # A: aprovou 1, reprovou 1, cursou 2; média simples (8+3)/2 = 5.5;
    # ponderada (8*4 + 3*2)/6 = 6.33.
    assert a["qtd_disc_cursadas_1ano"] == 2
    assert a["qtd_aprovacoes_1ano"] == 1
    assert a["qtd_reprov_disc_1ano"] == 1
    assert a["media_simples_1ano"] == pytest.approx(5.5)
    assert a["media_ponderada_1ano"] == pytest.approx(6.33, abs=0.01)
    # A conclusão (2022) está DEPOIS do snapshot atual (2023-12-31)? Não —
    # 2022 < 2023, então no snapshot atual A já é formado.
    assert a["formado_1ano"] == 0
    assert a["formado_atual"] == 1

    # B: trancou a disciplina no 1º ano.
    b = out[(out["codcur"] == 45024) & (out["situacao_1ano_label"] == "trancado")]
    assert b.iloc[0]["qtd_tranc_disc_1ano"] == 1
    assert b.iloc[0]["qtd_sem_tranc_1ano"] == 1

    # Reingresso C tem codpgm=2 e modalidade Transf USP.
    c = out[out["codpgm"] == 2].iloc[0]
    assert c["modalidade_ingresso"] == "Transf USP"
    assert c["codcur"] == 45070
    assert c["codhab"] == 4  # habilitação de ingresso, não a ênfase posterior
    assert c["qtd_habilitacoes_programa"] == 2


def test_questionario_ausente_e_raca_fallback() -> None:
    cfg = _cfg()
    dados = _dados_base()
    out = montar_dataset_ingressantes_evasao(cfg, dados)

    # FUVEST indisponível: colunas socio vazias, flag 0.
    for col in (
        "renda_familiar_faixa",
        "num_moradores",
        "renda_per_capita_faixa",
        "tipo_escola_em",
        "codqtn_usado",
    ):
        assert out[col].isna().all()
    assert (out["tem_questionario"] == 0).all()
    # Raça via COMPLPESSOA/RACACOR.
    a = out[out["codpgm"] == 1].sort_values("id_aluno").iloc[0]
    assert a["raca_cor"] in {"Branca", "Parda"}


def test_raca_cor_helper() -> None:
    dados = _dados_base()
    r = _raca_cor(dados)
    assert set(r["codpes"]) == {1, 2, 3}
    assert r.set_index("codpes").loc[1, "raca_cor"] == "Branca"


def test_ids_estaveis_e_deterministicos() -> None:
    cfg = _cfg()
    d1 = _dados_base()
    d2 = _dados_base()
    # Inverte a ordem das linhas de habilprog_programa — o mapa id_aluno não
    # deve mudar.
    for d in (d2,):
        d["habilprog_programa"] = (
            d["habilprog_programa"].iloc[::-1].reset_index(drop=True)
        )
    o1 = montar_dataset_ingressantes_evasao(cfg, d1)
    o2 = montar_dataset_ingressantes_evasao(cfg, d2)
    # A saída já é ordenada de forma determinística; os IDs devem coincidir
    # linha a linha independentemente da ordem de entrada.
    assert o1["id_aluno"].tolist() == o2["id_aluno"].tolist()
    assert len(o1) == len(o2)
