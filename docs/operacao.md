# Operação — ridescore

Procedimentos para rodar e manter, depois do deploy, o gerador de dados sintéticos (`ridescore_datagen`), a pipeline Bronze/Silver (`ridescore_pipeline`), o job de viagens (`ridescore_silver_trips`) e o encadeamento diário (`ridescore_daily`). Contexto e decisões em [ADR 0002](adr/0002-gerador-sintetico.md); contrato dos arquivos em [modelo de dados](modelo-de-dados.md).

## Como o job decide o que gerar

| Situação do catálogo | O que uma execução faz |
|---|---|
| sem estado (`ops.datagen_state` vazio) | backfill de 12 meses simulados (2025-12-01 a 2026-11-30) |
| backfill pela metade | continua o backfill de onde parou |
| backfill completo | avança `days` dias simulados (padrão 1) |

Parâmetros do job:

- `days` (padrão `1`): dias a avançar depois do backfill.
- `max_days` (padrão `0` = sem limite): máximo de dias por execução. Use `183` para fatiar o backfill em duas execuções de cerca de 40 min cada.

O estado só é gravado no fim de uma execução bem-sucedida. Se uma execução falhar, basta rodar de novo: os dias são regerados com os mesmos bytes e os arquivos são sobrescritos.

## Backfill em dev

Rode da sua máquina, com o seu perfil do CLI:

```bash
databricks bundle deploy -t dev --profile <perfil>
databricks bundle run ridescore_datagen -t dev --profile <perfil> --params max_days=183   # 1ª metade
databricks bundle run ridescore_datagen -t dev --profile <perfil>                          # restante
```

## Backfill em prod

Prod é implantado só pelo CI, e o job pertence ao service principal `ridescore-ci`, que também é a identidade de execução. Por isso, **não** use `bundle run -t prod` localmente: o bundle procuraria o deploy na sua pasta pessoal e não encontraria o job. Dispare o job já implantado:

**Pela interface:** *Jobs & Pipelines → `ridescore_datagen_prod` → seta ao lado de Run now → Run now with different parameters* → `max_days = 183`. Quando terminar, rode de novo com os parâmetros padrão.

**Pelo CLI:**

```bash
JOB_ID=$(databricks jobs list --name ridescore_datagen_prod --profile <perfil> -o json | jq '.[0].job_id')
databricks jobs run-now "$JOB_ID" --json '{"job_parameters": {"max_days": "183"}}' --profile <perfil>
databricks jobs run-now "$JOB_ID" --profile <perfil>
```

É preciso ter permissão no job (admins do workspace têm). Evite rodar dev e prod ao mesmo tempo: os dois disputam a mesma cota da Free Edition.

## Avançar o calendário

Depois do backfill, cada execução sem parâmetros gera um dia simulado (cerca de 15 s de processamento). Para avançar vários dias: `days=7`.

## Conferir o estado

```sql
SELECT last_simulated_day, config_hash, updated_at FROM ridescore_dev.ops.datagen_state;
```

Ao fim do backfill, `last_simulated_day = 2026-11-30`. Arquivos atrasados que ainda não chegaram ficam em `landing/raw/_pending/` e são liberados nas próximas execuções; isso é esperado.

## Resetar um catálogo

É necessário quando:

- algum parâmetro do `default_config.yml` mudou: o job falha com `ConfigMismatchError`;
- o **código** do gerador mudou: o job não detecta isso sozinho, então resete por conta própria.

```bash
databricks experimental aitools tools query \
  "DROP TABLE IF EXISTS ridescore_dev.ops.datagen_state" --profile <perfil>
for d in policyholder motorcycle policy device telemetry claim _pending; do
  databricks fs rm -r "dbfs:/Volumes/ridescore_dev/landing/raw/$d" --profile <perfil>
done
```

Depois, refaça o backfill. A pipeline já consumiu os arquivos antigos, então o reset precisa vir junto com um *full refresh* da pipeline e a reconstrução das viagens (veja abaixo).

## Pipeline Bronze/Silver

Depois de gerar dados, atualize a pipeline. Cada atualização processa só os arquivos novos (Auto Loader):

```bash
databricks bundle run ridescore_pipeline -t dev --profile <perfil>
databricks bundle run ridescore_silver_trips -t dev --profile <perfil>
```

A primeira atualização sobre o backfill de 12 meses leva cerca de 6 min; o job de viagens leva cerca de 35 min na primeira vez (o ano inteiro) e depois refaz só os últimos 4 dias. Em prod, como no gerador, dispare os jobs já implantados pela interface ou com `jobs run-now` / `pipelines start-update`.

**Encadeamento diário.** `ridescore_daily` roda gerar 1 dia → pipeline → viagens e `ops_views` (cerca de 16 min, quase tudo inicialização do serverless). O agendamento (06:00, horário de Brasília) é implantado **pausado** nos dois ambientes; para ativar, use *Jobs & Pipelines → `ridescore_daily_<alvo>` → Schedule → Resume*. Lembre que dev e prod disputam a mesma cota e que a Free Edition permite uma pipeline ativa por vez.

**Conferir a qualidade:**

```sql
SELECT dataset, expectation, sum(passed_records) passed, sum(failed_records) failed
FROM ridescore_dev.ops.expectation_metrics GROUP BY ALL ORDER BY ALL;

SELECT count(*) FROM ridescore_dev.silver.telemetry_late_quarantine;  -- ~1,5% da telemetria
```

**Full refresh** (apaga as tabelas da pipeline e reprocessa todo o landing): só depois de resetar o catálogo ou mudar o schema do Bronze. Depois dele, apague `silver.trips` e `silver.riding_events` e rode `ridescore_silver_trips`, que refaz tudo.

```bash
databricks bundle run ridescore_pipeline -t dev --profile <perfil> --full-refresh-all
databricks experimental aitools tools query \
  "DROP TABLE IF EXISTS ridescore_dev.silver.trips; DROP TABLE IF EXISTS ridescore_dev.silver.riding_events" --profile <perfil>
```

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| `ConfigMismatchError` | config mudou desde o último backfill | resetar o catálogo |
| job não encontrado no `bundle run -t prod` | prod é implantado pelo service principal | usar a interface ou `jobs run-now` |
| execução interrompida por cota | cota diária da Free Edition | rodar de novo no dia seguinte (idempotente) |
| pastas `_pending/release=…` antigas | atrasos ainda não liberados | normal; saem nas próximas execuções |
| `An active update ... already exists` | uma atualização que falhou está sendo repetida automaticamente | `databricks pipelines stop <pipeline_id>` e rode de novo |
| expectation `key_present` falhou a atualização | cadastro ou sinistro sem chave no landing | corrigir a origem; a regra impede um CDC inconsistente |
