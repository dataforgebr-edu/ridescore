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
   SILVER  telemetria limpa, viagens, eventos de pilotagem, históricos SCD2, PII segregada
   GOLD    métricas e features por condutor, score comportamental, carteira
                                 │
                                 ▼
   ML (MLflow + Unity Catalog): modelo baseline (perfil) × combinado (perfil + telemetria)
                                 │
                                 ▼
   Consumo: dashboard AI/BI · Genie · views governadas por persona
```

A lógica de telemetria (limpeza de GPS, segmentação de viagens, detecção de eventos, features) vive no pacote Python `ridescore`, com testes unitários, e é importada pela pipeline.

### Gerador sintético (Fase 1)

```
default_config.yml → population → world (endossos = CDC) → trips (telemetria) → noise ─┐
                                       └──────────────→ claims (risco latente) ────────┤
                                                                                       ▼
runner (dia a dia, puro) → landing (JSON gz por data de chegada; atrasados em _pending/)
job (Spark): estado em ops.datagen_state (MERGE) e chamada do runner
```

Detalhes do contrato em [modelo de dados](modelo-de-dados.md) e decisões no [ADR 0002](adr/0002-gerador-sintetico.md).

### Bronze e Silver (Fase 2)

```
landing/raw ─Auto Loader─► bronze.raw_*  (schema explícito, _rescued_data, data de chegada)
                               │
   ridescore_pipeline          ├─► silver.telemetry_clean        (chegada ≤ 3 dias, dedup, expectations)
                               ├─► silver.telemetry_late_quarantine
                               ├─► silver.*_history (AUTO CDC SCD2) · silver.claims
                               └─► ops.pipeline_event_log ─► ops.expectation_metrics
telemetry_clean ─► job ridescore_silver_trips (ridescore.telemetry via applyInPandas,
                   janela dos últimos dias, replaceWhere) ─► silver.trips · silver.riding_events

ridescore_daily = ridescore_datagen → ridescore_pipeline → ridescore_silver_trips
```

Decisões no [ADR 0003](adr/0003-bronze-silver.md).

> Status: Fases 0 (fundação), 1 (gerador) e 2 (Bronze/Silver) implementadas. Gold, ML, governança e consumo vêm nas fases seguintes.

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
2. Conceder ao SP `ALL PRIVILEGES` e `MANAGE` no catálogo `ridescore_prod` (e nada no `ridescore_dev`).
3. Criar no repositório GitHub os secrets de repositório `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID` e `DATABRICKS_CLIENT_SECRET`, e o environment `prod` (usado pelo deploy para proteção/aprovação).

As permissões de workspace **não** são dadas pela interface: o target `prod` do `databricks.yml` declara `CAN_MANAGE` para o SP (resolvido pelo nome `ridescore-ci` com *lookup*, sem gravar o Application ID no repositório). Prod é implantado **somente pelo CI**: sem `root_path`, o bundle fica na pasta pessoal do SP, que outros usuários não editam, e o SP é o dono do job.
