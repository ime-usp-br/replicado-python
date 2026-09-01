# Relatório — Turmas de Ingressantes do IME: Mapeamento, Vagas e Preditores do Pico de Ocupação

Data: 01/09/2026 · Escopo: semestre 2026.1 e série 2010–2026 (1S) · Fonte: cache `temp/cache_maquina_tempo/` (sem acesso ao banco)

---

## 1. Objetivo

Mapear, nas turmas de ingressantes do IME, as relações de **vagas ↔ cursos** (a quais cursos cada turma foi oferecida e com quantas vagas), avaliar se existe um **padrão bem definido**, e testar preditores do pico de ocupação (`nummtr_max`) e do alvo `delta = nummtr_max − estmtr`.

---

## 2. Mapeamento 2026.1: turmas de ingressantes

**Definição** (mesma do `dataset_alocacao`): disciplina obrigatória de 1º semestre curricular (`GRADECURRICULAR.numsemidl == 1`, `tipobg == 'O'`) ofertada em semestre ímpar.

- Escopo IME 2026.1: **142 turmas** (prefixos 45/MAC/MAE/MAT/MAP/MPM, sufixo ≥ 40, `tipmtr` N/nulo).
- Turmas de ingressantes: **32**, em **15 disciplinas**.

### Sufixo do `codtur` = "turma do curso"

O sufixo do código da turma atua como identificador do curso atendido, com mapa **idêntico em 2024.1/2025.1/2026.1** (1 exceção em 34 pares):

| sufixo | curso | vagas de ingresso (HABILITACAOGR ativa 1/jul/2026) |
|---|---|---|
| 41 | Estatística (turma mista Cv/Mat/MA/ESt) | 40 |
| 42, 47, 48 | Licenciatura | 150 (100+50) |
| 43 | Matemática Bacharelado / Estatística (misto) | 30 / 40 |
| 44 | Matemática Aplicada | 55 |
| 45 | BCC | 60 |
| 46 | Estatística | 40 |
| 51 | Estatística / MatB (compartilhada) | — |
| 54 | BMAC | 113 (BMAC 50 + ênfases 63) |

Vagas cadastrais de ingresso em 2026: **BCC 60, Licenciatura 150, BMAC 113, MA 55, MatB 30, Est 40**. Cursos com 0 na grade mas sem via de ingresso atual: 45051, 45010, 45021, 45022, 45023, 45030, 45040, 45050, 45060.

> A capacidade total das turmas (`numvagtur`/`DETTURMAGR`) é o **teto de sala** e costuma ser ≥ soma das vagas de ingresso (ex.: Lic 249 de sala vs 150 de ingresso); o preenchimento real gravita nas vagas de ingresso.

### Caracterização dos calouros (2026.1, 15 disciplinas)

| agregado | valor | nota |
|---|---|---|
| registros pós-corte | 1.673 | eventos no HIST (inclui ~190 reingressos tardios) |
| pares (calouro × turma) | 1.483 | cada calouro conta 1× por disciplina (mediana 4 turmas) |
| **calouros distintos** | **364** | o nº real de ingressantes |
| soma das **cotas por curso** | 448 | soma das vagas FUVEST por curso (não por disciplina) |

**Reais × cota por curso:** BCC 71/60, Lic 139/150, BMAC 51/113, MA 25/55, MatB 33/30, Est 45/40 → total **364/448 (81%)**. Subpreenchimento em MA e BMAC; BCC e Est estouram a cota.

> Atenção: somar `vagas_curso_2026` **por disciplina** (2102) não é headcount — cada curso repete em todas as disciplinas da grade.

---

## 3. Falta do estmtr tem explicação: os calouros já estão no sistema no Dia D

- **269 de 364 (73,9%)** são identificáveis no Dia D via `HABILPROGGR.dtaing ≤ 18/fev` (matrícula no curso concluída ~1 mês antes das aulas; mediana 23/jan). Com rastro extra de HIST pré-corte: **278 (76,4%)**.
- Os **95 restantes (26%)** só aparecem depois: 36 em 25/fev e ~58 em 3–17/mar (2ª chamada / lista de espera) — **irredutíveis para qualquer preditor rodando no Dia D**.

**Implicação**: uma feature "nº de calouros conhecidos por curso" (`dtaing ≤ Dia D`) é legítima na inferência e cobre ~74% do delta.

---

## 4. Correlação delta × ingressantes

- **`delta` correlaciona com os calouros reais por turma, não com as vagas cadastrais** (essas são constantes por disciplina → r ≈ 0):
  - 2026.1: `δ × n_calouros` → **Pearson 0.943**, Spearman 0.889, R² 0.889; OLS `δ ≈ −3.6 + 1.08·n_calouros`.
  - Estável em todos os anos (2018–2026): Pearson 0.88–0.97, R² 0.78–0.93, slope ≈ 0.85–1.08.
  - Filtrado pelos cursos que a turma atende no mapeamento: 0.948.
- Turmas **não-ingressantes**: correlação ~0 (−0.06) → o fenômeno é específico das turmas de ingressantes.

---

## 5. Variação temporal dos ingressantes por curso (2010–2026)

| curso | média | desvio | CV | min–max |
|---|---|---|---|---|
| Licenciatura | 164 | 4 | **2.7%** | 156–172 |
| Estatística | 48 | 4 | 7.5% | 42–56 |
| Mat B | 39 | 4 | 9.5% | 34–47 |
| Mat Apl | 28 | 3 | 9.6% | 24–35 |
| BMAC | 69 | 7 | 9.7% | 52–82 |
| BCC | 64 | 8 | 11.6% | 52–82 |

- Nº de calouros por curso é **quase determinístico no tempo** (CV ≤ 12%), apesar de as cotas cadastrais flutuarem (BCC 50→110→60; Lic 300→150; Est 40→80) — as flutuações de cota são em parte artefato de vigência do HABILITACAOGR.

---

## 6. Preditores do `nummtr_max` (turmas de ingressantes 1S, MAE por turma)

Por serem turmas de ingressantes, o `estmtr` é um baseline institucional péssimo (MAE ~31; 40,9 em 2021–26 — os calouros não estão contados no Dia D). Comparação out-of-sample:

| preditor | 2021–26 | 2013–26 | notas |
|---|---|---|---|
| `estmtr` (Júpiter) | 40.9 | 30.2 | baseline institucional |
| `estmtr` + média 3 anos de calouros da linhagem | 7.5 | 13.9 | ótimo no regime atual; explode em anos de regime antigo (2012/2017) |
| `estmtr` + média 3 deltas da linhagem | 7.1 | 13.4 | melhor determinístico simples |
| `estmtr` + calouros conhecidos no Dia D | 8.6 | 14.0 | — |
| `max(estmtr, média 3 nummtr_max)` | ~8 | 8.2 | o mais robusto entre os simples |
| `oracle` (calouros reais) | 5.9 | 14.4 | teto teórico (contaminado pelo regime antigo) |
| **LGBM (features do Dia D) OOS** | **6.3** | **6.8** | estável em todos os anos (4.8–9.6) |

### Fill por sufixo (lag zerado → média do sufixo no mesmo semestre)

- Recente: MAE **7.31 → 6.80**; global: 13.92 → 14.45 (degrada em anos velhos).
- **MAE por ano desde 2010** — outliers: **2012 (35.1) e 2017 (39.5)**, faixa ruim 2011/2013/2015: todos com **bias positivo** (superestimativa, +20 a +40), porque nesses anos o `estmtr` **já incluía os calouros** (delta real 2–20) e o preditor somava a coorte cheia.
- A partir de **2018** o regime muda (delta 33–46; calouros fora do estmtr) e o MAE colapsa para ≤ 8–10.

---

## 7. `cal_fora` — calouros não incluídos no estmtr

É **calculável diretamente**: por turma, calouros (`dtaing` do ano) com `dtacrihst > dta_corte` (o `estmtr` só conta `≤ corte`).

- **corr global `δ × cal_fora` = 0.952**, e acompanha o regime perfeitamente: 2012 δ=4,2/fora=4,3; 2017 δ=1,9/fora=6,3; 2016 δ=42,2/fora=41,0; 2026 δ=46,5/fora=46,0.
- Como preditor:
  - `estmtr + lag3(cal_fora)`: MAE global 14.1 — o lag não enxerga a virada de regime (sub nos anos de transição 2014/16/18 e over em 2017).
  - **Contemporâneo** `estmtr + (coorte_sufixo − cal_em_est)`: MAE global **11.8**, estável em todos os anos (8–16, sem explosões) mas com bias positivo e pior no regime atual (12.1 vs 6.8 do lag de calouros).
- Conclusão: `cal_fora` é a **prova do mecanismo** (δ = calouros fora do estmtr), mas o melhor preditor é a **combinação lag + correção contemporânea que o LGBM aprende sozinho**.

---

## 8. Consistência entre turmas de mesmo sufixo

- Sufixos **"puros"** (1 sufixo = 1 curso): **CV ≤ 8%** (2026.1: sufixo 42 = exatamente 45 calouros nas 4 turmas; sufixo 48 = 49–50; sufixo 45 = 61–71 de 72; sufixo 54 = 43–51 de 54). A mesma coorte cursa todas as disciplinas do sufixo.
- Sufixos **"mistos"** (43, 46, 47): CV 21–54% — o mesmo sufixo atende cursos diferentes (ex.: MAT0101-43 = MatB 29 calouros vs MAT0112-43 = Est 65) ou há turmas de reoferecimento (MAE1511-47: 6 calouros, estmtr 88).
- **Caso MAE1511**: aparece como "de calouro" porque o flag é a união sobre *todas* as versões de currículo — na habilitação **matutino** (codhab 2, vigente desde 2024) ela é do **1º semestre**, e na **noturna** (codhab 4, 100 vagas) é do **3º semestre**. Turmas `MAE1511-47`-like são falsos positivos do flag nesse sentido. Refinamento sugerido: usar currículos vigentes por semestre/habilitação (`CURRICULOGR.dtainicrl`/`dtafimcrl`) em vez de qualquer versão histórica.

---

## 9. Recomendações

1. **Usar LGBM como modelo principal** para as turmas de ingressantes (features do Dia D: `estmtr`, calouros conhecidos por curso via `dtaing`, capacidade, lags 1/3 da linhagem) — MAE 6.3 recente / 6.8 global, sem vazamento.
2. Manter um determinístico como **baseline de monitoramento**: `estmtr + média 3 deltas` (melhor simples) ou `max(estmtr, média 3 nummtr_max)` (mais robusto histórico). Se o MAE do modelo subir muito acima de ~7, algo mudou no regime de carga do Júpiter.
3. Se preferir determinístico: `estmtr + médias de calouros` por sufixo puro com fill — bom no regime atual (MAE 6.8) e simples de explicar; cuidado nos sufixos mistos (43/46/47) e na virada de regime.

---

## 10. Artefatos gerados (`temp/`)

- `analise_ingressantes_20261_turmas.csv` · `_cursos.csv` · `.habilitacoes.csv` · `_relacao_vagas.csv` · `_mapeamento_sufixo.csv`
- `analise_ingressantes_calouros_por_diaD.csv` · `analise_ingressantes_late_presenca.csv` · `analise_ingressantes_verify_turma.csv`
- `analise_ingressantes_serie_prog.csv` · `_serie_cota.csv` · `_serie_turmas.csv` · `analise_ingressantes_delta_correl_anos.csv`
- `experimento_ingressantes_data.csv` · `experimento_ingressantes_cal_fora.csv`
- Scripts em `temp/_analise/` (executados via imagem `argus` — python 3.12/pandas/scikit-learn/lightgbm), **sem acesso ao banco**.