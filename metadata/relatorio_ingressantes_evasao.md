# Relatório — Ingressantes da graduação do IME (2018–2025): socioeconômico e trajetória no 1º ano

## 1. Objetivo

Produzir um **CSV anonimizado** de todos os eventos de ingresso em cursos de
graduação do **IME-USP** com `dtaing` entre **2018 e 2025**, contendo:

- identificação/perfil do ingresso (curso, habilitação, turno, modalidade);
- variáveis **socioeconômicas** (renda, moradores, escola no EM, raça/cor);
- **trajetória acadêmica no 1º ano** e no **snapshot atual** (vínculo, notas,
  aprovações, reprovações e trancamentos).

O artefato visa apoiar estudo de **escolha de curso, evasão e retenção**
(Prof. Anatoly Yambartsev / Herbert Azevedo). A entrega inclui o CSV, o código
de extração e esta documentação (dicionário de campos em
`metadata/dataset_ingressantes_evasao.json`).

## 2. Universo e granularidade

- **Unidade**: `codundclg = 45` (IME). A coluna `unidade` é constante
  (`45 - IME`).
- **Unidade de ingresso = PROGRAMA** (`PROGRAMAGR.codpgm`, chave
  `(aluno, codpgm)`). Trocar de **habilitação/ênfase/turno no meio do curso**
  (ex.: ciclo básico → especialização) **não** cria um novo ingresso: continua
  sendo o mesmo `codpgm`. A linha guarda a **habilitação de ingresso** (a de
  menor `HABILPROGGR.dtaini`) e a coluna `qtd_habilitacoes_programa` informa
  quantas habilitações o programa teve.
- **População**: todo **programa** com `dtaing` em 2018–2025. Reingressos
  (`codpgm >= 2`) são incluídos: `codpgm` é o número de (re)ingresso da pessoa
  na USP, não o tipo de programa.
- **Uma linha = um programa**. Um mesmo aluno pode ter mais de uma linha
  (reingresso/2ª graduação); o `id_aluno` é o mesmo nas duas, distinguidas por
  `codpgm`.
- **Total**: **3.292 linhas**, **3.039 alunos distintos** (47 colunas).
  Em 1.339 programas há mais de uma habilitação registrada (histórico de
  mudança de ênfase/turno) — por isso a contagem por `(aluno, curso,
  habilitação, codpgm)` daria 4.821 (inflada) e **não** é a usada.

Distribuição anual e por curso de ingresso:

| ano | linhas |
|---|---|
| 2018 | 421 |
| 2019 | 409 |
| 2020 | 407 |
| 2021 | 385 |
| 2022 | 401 |
| 2023 | 409 |
| 2024 | 437 |
| 2025 | 423 |

| curso de ingresso | linhas |
|---|---|
| Matemática - Licenciatura (45024) | 1295 |
| Bacharelado em Ciência da Computação (45052) | 550 |
| BMAC (45070) | 534 |
| Estatística - Bacharelado (45061+45062) | 383 |
| Matemática - Bacharelado (45031) | 314 |
| Matemática Aplicada - Bacharelado (45042) | 216 |

`semestre_ingresso`: 3.239 em 1S e 53 em 2S. `codpgm`: 2.050 no 1º ingresso,
1.242 em reingressos (`>= 2`); 253 alunos têm mais de um programa na janela.

Os totais por ano conferem com a contagem de `PROGRAMAGR.dtaing` do escopo.
O `metadata/relatorio_ingressantes.md` conta apenas **calouros 1S de turmas de
ingressantes** (população diferente) e por isso não deve ser comparado
diretamente.

## 3. Definições dos campos calculados

### 3.1 "1º ano" e marco temporal

- **1º ano** = semestre de ingresso **+ o semestre letivo seguinte**
  (2 semestres). `ano_sem_ref_1ano` é esse segundo semestre
  (`ano*10+sem`, ex.: ingresso `2020.1` → marco `2020.2`).
- **Marco do 1º ano** (`dta_fim_1ano`) = fim letivo desse semestre:
  - **CALENDGR** (`tipdtagrd = 'Per Recup'`, `dtafim`) tem autoridade para
    2010–2019;
  - **fallback TURMAGR** (2020+): maior `dtafimtur` plausível da janela do
    semestre (1S: mai–ago; 2S: nov–abr), reusando
    `replicado.dataset_macrosensores`.
  - A flag interna `macro_fonte_calend` (não exportada) registra a fonte.
- **Snapshot atual** = **data de execução** do script (`ano_sem_ref_atual` =
  semestre dessa data). Tem **censura variável**: coortes antigas foram
  observadas por mais tempo que as recentes — por isso o snapshot "atual" é
  **descritivo**, não deve ser usado como alvo de previsão.

### 3.2 Vínculo (situação)

Regra de Ouro **point-in-time**: para cada `(codpes, codpgm)`, toma-se o
**último `HISTPROGGR.stapgm`** com `dtaoco <= marco` (1º ano) ou `<=` data de
extração. Usa-se a mesma lógica por **exclusão** de
`replicado.dataset_aluno._alunos_ativos`:

- `A`, `H`, `R`, `EH` → **ativo** (o programa continua vivo; `H` é o evento
  "ingressante → regular", não conclusão);
- `T` → **trancado**; `S` → **suspenso**;
- `E` → **formado** se o motivo (`motstapgm`) contém "Conclusão"; caso
  contrário **evadido** (cancelamento, sem frequência, transferência);
- sem evento → **sem_registro**.

`formado_*` também é 1 quando o aluno colou grau até o marco
(`max(HABILPROGGR.dtaclcgru)` **do programa** ≤ marco — pega a colação de
qualquer habilitação do mesmo `codpgm`).
`trancou_curso_*` é a existência de algum `stapgm='T'` até o marco.

### 3.3 Notas, aprovações e contagens

Só entram registros **consolidados point-in-time** (`HISTESCOLARGR.dtaultalt
<= marco`), nunca informação posterior ao marco.

- `media_simples_*` = média de `notfim` (nota final consolidada), 2 casas.
- `media_ponderada_*` = `Σ(notfim × (creaul+cretrb)) / Σ(creaul+cretrb)`,
  créditos via `DISCIPLINAGR`; ignora registros sem nota ou sem crédito.
- `qtd_disc_cursadas_*` = nº de `coddis` distintos com `rstfim` preenchido.
- `qtd_aprovacoes_*` = `rstfim ∈ {A, AR, D}`;
  `qtd_reprov_disc_*` = `rstfim ∈ {RN, RF, RA}`;
  `qtd_tranc_disc_*` = `rstfim = 'T'` (trancamento de **disciplina**).
- `qtd_sem_*` = nº de semestres distintos (`ano_sem` do `codtur`) com ao menos
  um evento do tipo.

> **Trancamento** aparece em duas colunas distintas e não devem ser
> confundidas: **disciplina** (`rstfim='T'` → `qtd_tranc_disc_*` /
> `qtd_sem_tranc_*`) e **programa/curso** (`HISTPROGGR.stapgm='T'` →
> `trancou_curso_*`).

## 4. Socioeconômicas — limitação de fonte (importante)

O questionário socioeconômico da FUVEST
(`QUESTIONARIO`, `QUESTOESPESQUISA`, `ALTERNATIVAQUESTAO`, `RESPOSTASQUESTAO`)
**não existe na réplica acessível**. Evidências (ver
`metadata/questionario_fuvest_map.md`, gerado por
`scripts/inspecionar_questionario_fuvest.py`):

- as quatro tabelas não constam em `INFORMATION_SCHEMA.TABLES` do banco
  `replicado` (305 tabelas; apenas `master`, `tempdb` e `replicado` visíveis);
- os *linked servers* `SALVADOR`/`repl_distributor` têm `DATA ACCESS` desligado;
- `PROGRAMAGR.rpaqtnfuv` é **100% nulo** no escopo IME (`~20k` linhas).

Consequências no CSV:

| coluna | situação |
|---|---|
| `renda_familiar_faixa` | **vazia** (sem fonte) |
| `num_moradores` | **vazia** (sem fonte) |
| `renda_per_capita_faixa` | **vazia** (derivada seria renda ÷ moradores) |
| `tipo_escola_em` | **vazia** (sem fonte) |
| `codqtn_usado` | **vazia** |
| `tem_questionario` | **0** em todas as linhas |
| `raca_cor` | **preenchida** via fonte alternativa `COMPLPESSOA.codraccor → RACACOR.dscraccor` (182 nulos, ~3,8%) |

`raca_cor` é **autodeclaração cadastral atual** (não necessariamente a do
momento do ingresso) e substitui a variável do questionário. A heurística
planejada de `renda_per_capita_faixa` (ponto médio das faixas) fica
documentada, porém inaplicável enquanto a fonte não estiver disponível.

**Para habilitar as variáveis FUVEST** é necessária uma conexão/catálogo que
exponha as quatro tabelas; ao reexecutar com essa fonte, o restante do
pipeline permanece igual (basta preencher o pivot de `RESPOSTASQUESTAO`).

## 5. Privacidade (LGPD)

- Nenhum `codpes`, nome, nome social, e-mail ou documento no CSV.
- `id_aluno` = `ALU_0001`, `ALU_0002`, … **determinístico e estável** por
  `codpes` (mapa construído em ordem de `codpes`); o mesmo aluno mantém o
  mesmo ID entre linhas/execuções.
- **Datas exatas não são exportadas** (só `ano`/`semestre` e o semestre de
  referência).
- **Risco residual**: em coortes pequenas, a combinação
  `curso + ano + turno + raça_cor` pode permitir reidentificação; recomenda-se
  supressão/agrupamento antes de qualquer divulgação externa (fora do escopo
  desta entrega).

## 6. Fontes e reprodutibilidade

| Variável | Tabela/coluna |
|---|---|
| Ingresso (ano/sem, codpgm) | `PROGRAMAGR.dtaing`, `HABILPROGGR` |
| Curso / unidade | `CURSOGR.codclg, nomcur` |
| Habilitação / turno | `HABILITACAOGR.nomhab, perhab` |
| Modalidade de ingresso | `PROGRAMAGR.tiping` + `TIPOINGRESSOGR.tipingxmlmec` |
| Vínculo (PIT) | `HISTPROGGR.dtaoco, stapgm, motstapgm` |
| Notas/rstfim/tranc/reprov | `HISTESCOLARGR.notfim, rstfim, dtacrihst, dtaultalt` |
| Créditos (média ponderada) | `DISCIPLINAGR.creaul, cretrb` |
| Fim do semestre letivo | `CALENDGR` (fallback `TURMAGR.dtafimtur`) |
| Raça/cor (fallback) | `COMPLPESSOA.codraccor` → `RACACOR.dscraccor` |

**Como refazer** (usa o cache local `temp/cache_maquina_tempo/`, sem túnel):

```bash
poetry run python scripts/extrair_ingressantes_evasao.py
# Renovar o cache no banco (requer túnel SSH — ver AGENTS.md):
poetry run python scripts/extrair_ingressantes_evasao.py --forcar-extracao
```

No ambiente sem Python local: `docker run --rm -v $PWD:/repo -w /repo
--entrypoint "" replicado-dev python scripts/extrair_ingressantes_evasao.py`.

Novos caches criados: `aux_tipoingresso_45.pkl`, `aux_racacor_45.pkl`,
`aux_habilprog_programa_45.pkl` (PROGRAMAGR × HABILPROGGR com `dtaini`, usado
para escolher a habilitação de ingresso), `aux_complpessoa_45.pkl`. Os demais
vêm de
`dataset_alocacao`/`dataset_aluno`.

## 7. Validação realizada

- **3.292 linhas** (programas); nenhuma duplicata em `(id_aluno, codpgm)`.
- **Zero `codpes`** e ausência de nomes/e-mails; `id_aluno` reprodutível
  (teste de estabilidade sob reordenação da entrada).
- Um programa com múltiplas habilitações vira **uma** linha (teste sintético,
  com a habilitação de ingresso mantida).
- Anos estritamente em 2018–2025 (2026 fora, por desenho).
- Snapshot do 1º ano não vaza eventos posteriores ao marco (teste sintético).
- Contagens de aprovação/reprovação/trancamento e médias conferidas em
  fixtures sintéticas (`tests/test_ingressantes_evasao.py`, 10 testes).
- Distribuições agregadas saneadas: situação no 1º ano
  (ativo 2930, evadido 272, trancado 88, formado 2); no snapshot atual
  (evadido 1326, ativo 1203, formado 725, trancado 38); média simples do 1º
  ano ≈ 5,78 (n=3233). `qtd_habilitacoes_programa`: 1 em 1953 programas,
  ≥2 em 1339.

## 8. Limitações

1. **FUVEST indisponível** (seção 4) — renda/escola vazias; raça via cadastro.
2. **Censura do snapshot atual** — o horizonte de acompanhamento difere entre
   coortes; não comparar diretamente `*_atual` entre anos.
3. **Reingressos** compartilham `id_aluno` com o 1º ingresso; as métricas do
   evento referem-se ao `(codpes, codpgm)` do próprio ingresso.
4. **Média**: usa `notfim` (nota final consolidada); registros sem nota
   consolidada no marco ficam de fora. Média ponderada usa `creaul+cretrb`.
5. **`coddis` contados por disciplina distinta** (não por tentativa): uma
   reprovação seguida de aprovação na mesma disciplina conta 1 em cada
   contagem.
6. **Reidentificação** em coortes pequenas (seção 5).

## 9. Artefatos

- `temp/dataset_ingressantes_evasao.csv` — dataset anonimizado (46 colunas).
- `metadata/dataset_ingressantes_evasao.json` — dicionário de campos.
- `metadata/questionario_fuvest_map.md` + `temp/questionario_fuvest_map.csv` —
  veredito do gate FUVEST.
- `replicado/ingressantes_evasao.py` — pipeline.
- `scripts/extrair_ingressantes_evasao.py` — CLI.
- `scripts/inspecionar_questionario_fuvest.py` — spike FUVEST.
- `tests/test_ingressantes_evasao.py` — testes.
