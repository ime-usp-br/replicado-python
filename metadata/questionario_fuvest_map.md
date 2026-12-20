# Mapa do questionário socioeconômico FUVEST (graduação)

Gerado em 2026-11-05T19:12:33.751948+00:00 — janela 2018-2025.

Script: `scripts/inspecionar_questionario_fuvest.py`.

## Status das tabelas

| Tabela | Disponível |
| --- | --- |
| `QUESTIONARIO` | NÃO |
| `QUESTOESPESQUISA` | NÃO |
| `ALTERNATIVAQUESTAO` | NÃO |
| `RESPOSTASQUESTAO` | NÃO |

## Veredito do gate

**Fonte indisponível nesta réplica.** As tabelas `QUESTIONARIO`, `QUESTOESPESQUISA`, `ALTERNATIVAQUESTAO`, `RESPOSTASQUESTAO` não existem no banco `replicado` acessível por esta conexão. Consequências para o CSV de ingressantes/evasão:

- `renda_familiar_faixa`, `num_moradores`, `renda_per_capita_faixa` e `tipo_escola_em`: **sem fonte** → saem vazias, com `tem_questionario=0`.
- `raca_cor`: usada a **fonte alternativa** documentada — `COMPLPESSOA.codraccor` → `RACACOR.dscraccor`.
- `codqtn_usado`: vazio (nenhum questionário aplicável).

Para habilitar as variáveis FUVEST é preciso uma conexão/catálogo que exponha as quatro tabelas (hoje indisponíveis: `INFORMATION_SCHEMA.TABLES` não as lista e `PROGRAMAGR.rpaqtnfuv` é 100% nulo no escopo IME).
