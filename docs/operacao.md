# Operação — ridescore

Procedimentos para rodar e manter o gerador de dados sintéticos (`ridescore_datagen`) depois do deploy. Contexto e decisões em [ADR 0002](adr/0002-gerador-sintetico.md); contrato dos arquivos em [modelo de dados](modelo-de-dados.md).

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

Depois, refaça o backfill. Em prod, o reset apaga dados que a pipeline já consumiu: faça-o junto com um *full refresh* da pipeline (a partir da Fase 2).

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| `ConfigMismatchError` | config mudou desde o último backfill | resetar o catálogo |
| job não encontrado no `bundle run -t prod` | prod é implantado pelo service principal | usar a interface ou `jobs run-now` |
| execução interrompida por cota | cota diária da Free Edition | rodar de novo no dia seguinte (idempotente) |
| pastas `_pending/release=…` antigas | atrasos ainda não liberados | normal; saem nas próximas execuções |
