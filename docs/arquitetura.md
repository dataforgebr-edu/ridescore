# Arquitetura — ridescore

## Problema

Uma seguradora de motos quer precificar pelo comportamento real de pilotagem, e não apenas pelo perfil cadastral. O app do segurado envia telemetria (GPS e acelerômetro) em lotes; o ridescore transforma esse dado bruto e ruidoso em um **score de risco do condutor** governado e mede quanto a telemetria melhora a estimativa de risco em relação a um modelo baseado só no perfil.

## Visão geral

```
 [gerador sintético] ──► Volume landing/raw/{telemetry,policyholder,policy,...}/date=AAAA-MM-DD/
                                 │  Auto Loader (availableNow)
                                 ▼
   Lakeflow Declarative Pipeline
   BRONZE  dados brutos + metadados de arquivo
   SILVER  telemetria limpa, viagens, eventos de pilotagem, dimensões SCD2, PII segregada
   GOLD    métricas e features por condutor, score comportamental, carteira
                                 │
                                 ▼
   ML (MLflow + Unity Catalog): modelo baseline (perfil) × combinado (perfil + telemetria)
                                 │
                                 ▼
   Consumo: dashboard AI/BI · Genie · views governadas por persona
```

A lógica de telemetria (limpeza de GPS, segmentação de viagens, detecção de eventos, features) vive no pacote Python `ridescore`, com testes unitários, e é importada pela pipeline.

> Status: a Fase 0 (fundação) está implementada. As camadas acima são construídas nas fases seguintes.

## Ambientes

Um único workspace (Databricks Free Edition), com ambientes separados por catálogo — ver [ADR 0001](adr/0001-capacidades-da-plataforma.md).

| Ambiente | Catálogo | Deploy |
|---|---|---|
| dev | `ridescore_dev` | manual, `databricks bundle deploy -t dev` |
| prod | `ridescore_prod` | GitHub Actions após merge na `main` (service principal) |

Os jobs são implantados com agendamento **pausado** nos dois ambientes; a Free Edition permite uma pipeline ativa por tipo, então dev e prod não rodam simultaneamente.

## Layout no Unity Catalog

| Schema | Conteúdo |
|---|---|
| `landing` | volume `raw` (`/Volumes/<catálogo>/landing/raw/`) com os arquivos recebidos |
| `bronze` | dados ingeridos como chegaram |
| `silver` | dados limpos, deduplicados e conformados |
| `gold` | agregados, features e scores para o negócio |
| `ml` | conjuntos de treino e modelos registrados |
| `governed` | funções de máscara/filtro, mapeamento de personas, views governadas |
| `ops` | métricas de qualidade, estado do gerador, observabilidade |

O job `ridescore_platform_check_<target>` verifica esse layout a cada deploy.

## Desenvolvimento local

```bash
uv sync
uv run pytest
uv run pre-commit install
```

## CI/CD

- **`ci`** (PR e push na `main`): guarda de caminhos proibidos, `ruff`, `pytest` e, quando as credenciais existem, `databricks bundle validate` para dev e prod.
- **`deploy-prod`** (após `ci` verde em push na `main`): `bundle deploy -t prod` e job de verificação.

### Configuração do service principal de CI

1. Criar o service principal `ridescore-ci` e um secret OAuth para ele.
2. Conceder ao SP, no catálogo `ridescore_prod`: `USE CATALOG`, `CREATE SCHEMA`, `MANAGE` (ou transferir a propriedade dos schemas e do volume ao SP).
3. Conceder ao SP permissão `CAN_MANAGE` na pasta `/Workspace/Shared/.bundle/ridescore/prod` e no job de prod.
4. Criar no repositório GitHub os secrets de repositório `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID` e `DATABRICKS_CLIENT_SECRET`, e o environment `prod` (usado pelo deploy para proteção/aprovação).
