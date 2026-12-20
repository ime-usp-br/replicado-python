# Metadados dos datasets

Este diretório documenta cada dataset produzido pelo pipeline em
`replicado/*` / `scripts/*`. Para cada dataset há um arquivo **JSON**
(compatível com o Gemini/Google AI Studio) com:

- **Metadados comuns** (objeto `dataset`): identificador, nome, descrição,
  versão, proprietário, formato, periodicidade, escopo, tabelas-fonte,
  pipeline de geração e como refazer.
- **Dicionário de campos** (array `fields`): para cada coluna — tipo, papel
  (`id` / `feature` / `target`), o significado da coluna, a origem dos dados
  (tabela/coluna do Replicado) e, em alto nível, como o valor foi obtido.

Regras gerais válidas para todos os datasets:

- **Escopo da unidade**: `codundclg = 45` (IME), prefixos de disciplina
  `45, MAC, MAE, MAT, MAP, MPM`, `sufixo_min = 40`, anos `2010+`
  (`ANO_MAX` = ano corrente em runtime), `dias_corte = 5` (Dia D =
  `dtainitur − 5d`). Ver `.env` (`REPLICADO_*`).
- **Anonimização LGPD**: nunca há `codpes` nos artefatos finais (aluno →
  `id_aluno` (ALU_XXXX); docente → `ID_N` determinístico).
- **Point-in-time**: nenhuma feature usa informação consolidada depois do
  "Dia D" (regra de ouro; colunas que vazam o alvo são descartadas).
- **Refazer um dataset**: todos os scripts rodam **sem túnel** sobre o cache
  em `temp/cache_maquina_tempo/` (re-extração só é necessária para renovar o
  cache; para isso é preciso o túnel SSH — ver `AGENTS.md`).

## Datasets documentados

| Dataset | Arquivo | Linha = | Classe/script |
| --- | --- | --- | --- |
| `dataset_alocacao` | `temp/dataset_alocacao.csv` | turma (disciplina × semestre) | `replicado/dataset_alocacao.py` · `scripts/build_dataset.py` |
| `dataset_aluno` | `temp/dataset_aluno.csv` (+ sufixos `_sf`, `_bl`, `_xc`, `_par`) | par aluno × turma | `replicado/dataset_aluno.py` · `scripts/build_dataset_aluno.py` |
| `rel_conflitos_horarios` | `temp/rel_conflitos_horarios.parquet` | par de turmas com choque de horário | `replicado/conflitos_horarios.py` · `scripts/build_conflitos_horarios.py` |
| `dataset_ingressantes_evasao` | `temp/dataset_ingressantes_evasao.csv` | programa de ingresso (aluno × codpgm), 2018-2025 | `replicado/ingressantes_evasao.py` · `scripts/extrair_ingressantes_evasao.py` |

## Artefatos de validação (não persistentes)

Produzidos durante investigação e **carecas** de metadados próprios; não são
datasets de treino:

- `temp/validacao_estmtr.csv` — validação da regra `estmtr` contra o ground
  truth (MAE 2.66, corr 0.980) — `scripts/maquina_tempo_estmtr.py`.
- `temp/alvo_pico_ocupacao.csv` — reconstrução de `T_pico` (`nummtr_max`).
  — `scripts/alvo_pico_ocupacao.py`.
- `temp/turmas_internas.csv` — ground truth manual 2022-2026.

## Esquema de um arquivo de metadados

```json
{
  "dataset": {
    "id": "slug",
    "name": "nome humano",
    "description": "finalidade e granularidade",
    "version": "1.0",
    "owner": "responsável",
    "license": "licença/uso",
    "format": "csv | parquet",
    "path": "caminho relativo",
    "updated": "timestamp ISO da última geração — timestamp do arquivo",
    "rows": 1234,
    "columns": 10,
    "granularity": "o que define uma linha",
    "scope": { "codundclg": 45, "...": "..." },
    "source_tables": ["tabela1", "tabela2"],
    "pipeline": "função/script que gera o artefato",
    "rebuild": "comando para regenerar",
    "notes": "avisos de uso/leakage"
  },
  "fields": [
    {
      "name": "coluna",
      "type": "dtype aproximado",
      "role": "id | feature | target",
      "description": "o que a coluna significa",
      "source": "origem: tabela/coluna ou derivação",
      "derivation": "como foi obtida, em alto nível",
      "notes": "avisos (vazamento, nulos, etc.) — opcional"
    }
  ]
}
```