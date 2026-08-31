"""Testes da detecção de choques de horário em ``replicado.conflitos_horarios``.

Cobrem as regras de domínio do ``AGENTS.md`` em dados sintéticos:

- horários disjuntos no mesmo dia → sem choque;
- sobreposição parcial e total no mesmo dia → choque com ``min_overlap``;
- dias diferentes → sem choque;
- disciplina com ``stapmdcfthor == 'S'`` → par marcado ``permite_choque=1``;
- canonicidade ``codtur_a < codtur_b`` (sem reflexo/duplicata);
- versão da disciplina inativa no Dia D e turma cancelada → descartadas;
- ``obter_matriz_conflito_semestre`` (matriz bool simétrica pronta p/ O(1)).

Roda **sem banco/túnel** (dados sintéticos).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from replicado.conflitos_horarios import (
    _normalizar_dia,
    _para_minutos,
    extrair_conflitos_horarios,
    obter_matriz_conflito_semestre,
)
from replicado.dataset_alocacao import DatasetConfig


def _cfg(**kw) -> DatasetConfig:
    base = dict(
        codundclg=45,
        prefixos=("MAC",),
        sufixo_min=40,
        ano_min=2010,
        ano_max=2026,
        dias_corte=5,
    )
    base.update(kw)
    return DatasetConfig.from_env(**base)


def _turma(coddis, verdis, codtur, dtainitur="2024-02-20", statur="C"):
    return {
        "coddis": coddis,
        "verdis": verdis,
        "codtur": codtur,
        "tipmtr": None,
        "dtainitur": pd.Timestamp(dtainitur),
        "statur": statur,
    }


def _ocup(coddis, verdis, codtur, diasmnocp, horent, horsai):
    return {
        "coddis": coddis,
        "verdis": verdis,
        "codtur": codtur,
        "codperhor": 1,
        "diasmnocp": diasmnocp,
        "horent": horent,
        "horsai": horsai,
    }


def _disc(coddis, verdis, dtaatvdis="2000-01-01", dtadtvdis=None, stapmdcfthor="N"):
    return {
        "coddis": coddis,
        "verdis": verdis,
        "dtaatvdis": pd.Timestamp(dtaatvdis),
        "dtadtvdis": pd.Timestamp(dtadtvdis) if dtadtvdis else None,
        "stapmdcfthor": stapmdcfthor,
    }


def _dados(turmas, ocup, disciplina) -> dict[str, pd.DataFrame]:
    return {
        "turmas": pd.DataFrame(turmas),
        "ocup": pd.DataFrame(ocup),
        "disciplina": pd.DataFrame(disciplina),
    }


# ---------------------------------------------------------------------------
# Helpers de parse
# ---------------------------------------------------------------------------
def test_para_minutos() -> None:
    assert _para_minutos("08:20") == 500
    assert _para_minutos("0830") == 510
    assert _para_minutos("1200") == 720
    assert _para_minutos("830") == 510  # sem zero à esquerda (Sybase)
    assert np.isnan(_para_minutos(None))
    assert np.isnan(_para_minutos(""))
    assert np.isnan(_para_minutos("abc"))


def test_normalizar_dia() -> None:
    assert _normalizar_dia("2SG") == "seg"
    assert _normalizar_dia("seg") == "seg"
    assert _normalizar_dia("SEGUNDA-FEIRA") == "seg"
    assert _normalizar_dia("3TR") == "ter"
    assert _normalizar_dia(None) != _normalizar_dia("seg")
    assert _normalizar_dia("desconhecido") == "desconhecido"


# ---------------------------------------------------------------------------
# Detecção de choques (extrair_conflitos_horarios)
# ---------------------------------------------------------------------------
def _baseline_turmas():
    return [
        _turma("MAC0101", 1, "2024141"),
        _turma("MAC0102", 1, "2024142"),
    ]


def test_espelha_esquema_de_saida() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.columns.tolist() == [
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
    assert out.dtypes["ano_sem"] == np.int32
    assert out.dtypes["sufixo_a"] == np.int16
    assert out.dtypes["min_overlap"] == np.int16
    assert out.dtypes["permite_choque"] == np.bool_


def test_horarios_disjuntos_sem_choque() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "09:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:30", "10:30"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.empty


def test_sobreposicao_parcial_gera_choque() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert len(out) == 1
    r = out.iloc[0]
    assert r["codtur_a"] == "2024141"  # canônico: a < b
    assert r["codtur_b"] == "2024142"
    assert r["diasmnocp"] == "seg"
    assert r["ano_sem"] == 20241
    assert r["min_overlap"] == 60


def test_sobreposicao_total_gera_choque() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "08:30", "09:30"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert len(out) == 1
    assert out.iloc[0]["min_overlap"] == 60


def test_dias_diferentes_sem_choque() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "ter", "08:00", "10:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.empty


def test_flag_permite_choque_quando_stapmdcfthor_s() -> None:
    # Disciplina A permite formalmente conflito → par presente, flag ligada.
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1, stapmdcfthor="S"), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert len(out) == 1
    assert bool(out.iloc[0]["permite_choque"])


def test_sem_flag_n_impeditivo() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert not bool(out.iloc[0]["permite_choque"])


def test_pares_canonico_sem_duplicata() -> None:
    # 3 turmas sobrepostas em bloco igual → 3 pares únicos (a<b), sem reflexo.
    turmas = [
        _turma("MAC0101", 1, "2024141"),
        _turma("MAC0102", 1, "2024142"),
        _turma("MAC0103", 1, "2024143"),
    ]
    dados = _dados(
        turmas,
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "08:00", "10:00"),
            _ocup("MAC0103", 1, "2024143", "seg", "08:00", "10:00"),
        ],
        [_disc(d["coddis"], d["verdis"]) for d in turmas],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert len(out) == 3
    pares = set(zip(out["codtur_a"], out["codtur_b"], strict=True))
    assert pares == {
        ("2024141", "2024142"),
        ("2024141", "2024143"),
        ("2024142", "2024143"),
    }
    assert (out["codtur_a"] < out["codtur_b"]).all()


def test_multiplos_dias_geram_uma_linha_por_dia() -> None:
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0101", 1, "2024141", "qui", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
            _ocup("MAC0102", 1, "2024142", "qui", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert len(out) == 2
    assert sorted(out["diasmnocp"]) == ["qui", "seg"]
    # 1 linha por par e dia (sem colapsar dias distintos)
    assert out.groupby(["codtur_a", "codtur_b"]).size().eq(2).all()


def test_versao_inativa_no_dia_d_descarta_turma() -> None:
    # Versão começa DEPOIS do Dia D (dtaatvdis > dta_corte=2024-02-15).
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1, dtaatvdis="2024-05-01"), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.empty


def test_versao_desativada_antes_do_dia_d_descarta() -> None:
    # Versão já desativada ao corte (dtadtvdis <= dta_corte).
    dados = _dados(
        _baseline_turmas(),
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [
            _disc("MAC0101", 1, dtadtvdis="2020-01-01"),
            _disc("MAC0102", 1),
        ],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.empty


def test_turma_cancelada_statur_d_descartada() -> None:
    dados = _dados(
        [_turma("MAC0101", 1, "2024141"), _turma("MAC0102", 1, "2024142", statur="D")],
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
        ],
        [_disc("MAC0101", 1), _disc("MAC0102", 1)],
    )
    out = extrair_conflitos_horarios(_cfg(), dados)
    assert out.empty


# ---------------------------------------------------------------------------
# Matriz O(1) de um semestre
# ---------------------------------------------------------------------------
def _conflitos_fixture() -> pd.DataFrame:
    turmas = [
        _turma("MAC0101", 1, "2024141"),
        _turma("MAC0102", 1, "2024142"),
        _turma("MAC0103", 1, "2024143"),
        _turma("MAC0104", 1, "2024144"),
    ]
    dados = _dados(
        turmas,
        [
            _ocup("MAC0101", 1, "2024141", "seg", "08:00", "10:00"),
            _ocup("MAC0102", 1, "2024142", "seg", "09:00", "11:00"),
            _ocup("MAC0103", 1, "2024143", "seg", "08:00", "10:00"),
            _ocup("MAC0104", 1, "2024144", "ter", "08:00", "10:00"),
        ],
        [_disc(d["coddis"], d["verdis"]) for d in turmas],
    )
    return extrair_conflitos_horarios(_cfg(), dados)


def test_matriz_conflito_semestre() -> None:
    df = _conflitos_fixture()
    lista = ["2024141", "2024142", "2024143", "2024144"]
    m = obter_matriz_conflito_semestre(df, 20241, lista)
    assert m.shape == (4, 4)
    assert m.dtype == np.bool_
    # Todos os pares da segunda conflitam entre si (bloco 08:00-10:00 x
    # 09:00-11:00 também se cruza); a turma da terça não conflita com ninguém.
    assert m[0, 1] and m[1, 0]
    assert m[0, 2] and m[2, 0]
    assert m[1, 2] and m[2, 1]
    assert not m[0, 3] and not m[1, 3] and not m[2, 3]
    # simetria e diagonal nula
    assert (m == m.T).all()
    assert not np.diag(m).any()


def test_matriz_conflito_filtra_semestre_e_turmas_ausentes() -> None:
    df = _conflitos_fixture().copy()
    # semestre sem conflitos (turma solitária) → matriz zerada
    m = obter_matriz_conflito_semestre(df, 20242, ["2024141"])
    assert m.shape == (1, 1)
    assert not m[0, 0]
    # turma fora da lista não participa
    m = obter_matriz_conflito_semestre(df, 20241, ["2024141", "2024142", "2024149"])
    assert m.shape == (3, 3)
    assert m[0, 1] and not m[0, 2] and not m[1, 2]


def test_matriz_conflito_vazia() -> None:
    from replicado.conflitos_horarios import _schema_vazio

    assert obter_matriz_conflito_semestre(_schema_vazio(), 20241, []).shape == (0, 0)
