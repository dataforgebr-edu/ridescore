# ADR 0003 — Camadas Bronze e Silver

- **Status:** aceito
- **Data:** 2026-12-15

## Contexto

A Fase 2 transforma os arquivos do landing ([ADR 0002](0002-gerador-sintetico.md)) em dados confiáveis. Para isso, precisa tratar cada item do catálogo de ruído (duplicatas, linhas fora de ordem, campos corrompidos, saltos de GPS, perdas de sinal, caudas paradas, dados atrasados), montar o histórico dos cadastros (endossos) e transformar pontos em viagens e eventos de pilotagem. Restrições: Databricks Free Edition (somente serverless, uma pipeline ativa por vez) e lógica testável fora do Databricks.

## Decisão

1. **Pipeline declarativa para o que é incremental.** A `ridescore_pipeline` (Lakeflow, serverless) tem:
   - **Bronze:** Auto Loader com **schema explícito** (o contrato do landing). Um valor que não cabe no tipo, como `"N/A"` num campo numérico, vira `null` e é guardado em `_rescued_data`. Metadados: arquivo de origem, data de chegada (`date=` da pasta) e momento da ingestão.
   - **Silver:** telemetria limpa, quarentena de atrasados, históricos SCD2 via AUTO CDC (`sequence_by = updated_at`) e sinistros (SCD1 por `claim_id`, ordenados pela data de chegada e depois pela ingestão: no backfill, vários dias entram no mesmo lote com o mesmo `_ingested_at`). Datas ilegíveis viram `null` com `try_to_timestamp` / `try_cast`, sem derrubar a atualização em modo ANSI, e a sessão usa fuso UTC.
2. **Atraso é regra de negócio, medida pela data de chegada.** Um ponto é aceito se chega até **3 dias** depois do dia do evento (`datediff(_arrival_date, event_date) <= 3`). Acima disso, vai para `silver.telemetry_late_quarantine`. A regra é determinística: não depende de quando a pipeline roda nem da ordem dos arquivos. O dedup por (`device_id`, `event_ts`) usa um watermark de **4 dias** sobre o **momento da ingestão** (`_ingested_at`), que só cresce. Assim o estado do dedup fica limitado, sem descartar ponto aceito mesmo que o Auto Loader leia os arquivos fora da ordem de chegada. Um watermark sobre `event_ts` descartaria em silêncio um ponto antigo lido depois de arquivos mais novos.
3. **Expectations em três níveis.**

   | Nível | Regras |
   |---|---|
   | descarta a linha | telemetria sem `device_id` ou `event_ts` |
   | falha a atualização | cadastro ou sinistro sem chave (quebraria o CDC) |
   | só registra | GPS impreciso (≥ 100 m), `_rescued_data`, velocidade fora de [0, 250], CPF inválido, e-mail nulo, vigência invertida, valor de sinistro ≤ 0 |

   O event log da pipeline é publicado em `ops.pipeline_event_log`, e a view `ops.expectation_metrics` resume as linhas aprovadas e reprovadas por regra. A validação do CPF é uma expressão SQL (dígitos verificadores), sem UDF.
4. **Viagens e eventos fora da pipeline, por recompute de janela.** A lógica é pandas puro (`ridescore.telemetry`), testada contra o próprio gerador. Ela roda no Spark via `applyInPandas` (uma chamada por dispositivo-dia) no job `ridescore_silver_trips`. Como um ponto aceito pode chegar até 3 dias depois, o job refaz os dias de `[último dia já processado − 3, último dia com telemetria]` e substitui exatamente esses dias com `replaceWhere`. A segmentação roda uma vez por dispositivo-dia: viagens e eventos saem juntos numa tabela de staging (`ops.trips_staging`, apagada no fim), porque o serverless não tem `cache` e duas escritas recalculariam o pandas. Se `trips` tiver dias além da telemetria limpa (depois de um full refresh com menos dados), a janela vai até eles e os esvazia. Os ids são determinísticos (`trip_id = device_id + início`), então reexecutar não duplica nada.
5. **Segmentação por movimento.** Uma viagem é uma sequência de pontos em movimento (≥ 3 km/h) sem pausa maior que **10 min** entre eles. Perdas de sinal curtas não quebram a viagem, e a cauda parada (moto desligada, app ligado) fica fora automaticamente. Cortar só por "10 min sem leitura" juntaria duas viagens: no gerador, a próxima partida pode vir 60 s depois da cauda.
6. **GPS inválido** (posição ausente, precisão ≥ 100 m, ou pico isolado com velocidade implícita > 250 km/h na entrada e na saída) fica fora do cálculo de distância e é contado em `gps_outliers`.
7. **Eventos:** frenagem brusca (`accel_x` ≤ −3,5 m/s²), aceleração brusca (≥ 3,5), curva brusca (|`accel_y`| ≥ 3,0) e excesso de velocidade (> 70 km/h). Pontos consecutivos do mesmo tipo formam um único evento.
8. **Orquestração:** o job `ridescore_daily` encadeia gerar → pipeline → viagens, e em paralelo às viagens a tarefa `ops_views` recria `ops.expectation_metrics`. Ele é implantado com o agendamento pausado (ativar é decisão operacional).
9. **PII ainda não separada.** `silver.policyholder_history` (criada como `dim_policyholder`; os históricos SCD2 foram renomeados de `dim_*` para `*_history` para não se confundirem com as dimensões de consumo da Gold) guarda os atributos cadastrais como chegam. A separação em `policyholder_pii` e uma dimensão pseudonimizada, as máscaras e os grants ficam para a fase de governança.

## Resultados medidos (dev, 12 meses simulados + 1 dia, após o full refresh da Silver)

| Medida | Valor |
|---|---|
| 1ª atualização da pipeline (ano inteiro) | ~6 min |
| telemetria Bronze → Silver | 72,6 mi → 70,8 mi pontos |
| quarentena (chegada > 3 dias) | 1,06 mi pontos (1,47%) |
| campos resgatados (`_rescued_data`) | 0,05% |
| reconciliação | Silver = pontos distintos dentro da tolerância, **exatamente** (nada perdido no watermark) |
| SCD2 | 1.178 versões para 1.000 segurados; uma versão atual por chave, sempre a de `updated_at` mais recente |
| recompute de viagens (ano inteiro) | 25 min (segmentação em uma passada); 571.077 viagens, 5,47 mi km; reexecução dá totais idênticos |
| eventos | 734 mil (aceleração 172 mil, frenagem 165 mil, curva 89 mil, velocidade 309 mil); todo evento aponta para uma viagem existente |

## Consequências

- **Viagens não cruzam a meia-noite (UTC).** O gerador garante isso e o recompute trabalha por dia. Dados reais exigiriam juntar viagens entre dias.
- O job de viagens grava `riding_events` antes de `trips`. O último dia de `trips` define a próxima janela, então uma execução interrompida entre as duas escritas é refeita por completo na seguinte.
- O job de viagens lê `telemetry_clean` em lote. Se a pipeline precisar de *full refresh*, depois dele rode o job de viagens com a tabela `silver.trips` apagada (o job refaz tudo).
- Com amostragem de 5 a 10 s, parte das manobras bruscas não aparece (ADR 0002). Por isso as métricas da Gold serão normalizadas por distância.
- Na Free Edition, uma pipeline que falha em modo de produção tenta de novo sozinha. Em dev, pare a atualização (`databricks pipelines stop`) antes de corrigir e reimplantar.
- A lógica da pipeline importa o pacote `ridescore` direto do código-fonte (`root_path`), sem wheel.
