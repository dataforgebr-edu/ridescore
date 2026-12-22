# Modelo de dados — ridescore

Todos os dados são **sintéticos**, gerados pelo pacote `ridescore.datagen` (ver [ADR 0002](adr/0002-gerador-sintetico.md)). Este documento descreve o contrato da zona de chegada (landing), que é a entrada da pipeline. As camadas Bronze e Silver estão descritas mais abaixo ([ADR 0003](adr/0003-bronze-silver.md)); a Gold será documentada na Fase 3.

## Landing (`/Volumes/{catálogo}/landing/raw/`)

```
raw/
  policyholder/date=AAAA-MM-DD/part-AAAAMMDD-000.json.gz
  motorcycle/  date=.../
  policy/      date=.../
  device/      date=.../
  telemetry/   date=AAAA-MM-DD/part-{dia do evento}-{shard}.json.gz
  claim/       date=.../
  _pending/    (outbox interno do gerador: ignorado pelo Spark)
```

- `date=` é a **data de chegada** do lote, não a data do evento. O dia do evento está no nome do arquivo (`part-{AAAAMMDD}-…`) e, na telemetria, em `event_ts`.
- Formato: JSON Lines comprimido com gzip, um objeto por linha.
- Reexecutar o gerador para o mesmo dia sobrescreve os mesmos arquivos (idempotente).

### Cadastros (CDC)

Cada lote traz **só as linhas que mudaram** naquele dia, com o estado completo da linha e `updated_at` (timestamp UTC da mudança). No primeiro dia simulado chega o cadastro completo. A pipeline usa `updated_at` como ordem de sequência no AUTO CDC para montar o histórico SCD2.

| Entidade | Chave | Campos |
|---|---|---|
| `policyholder` | `policyholder_id` | `cpf`, `full_name`, `email`, `phone`, `birth_date`, `gender`, `marital_status`, `has_children`, `address_line`, `zip_code`, `license_date`, `usage_type` (leisure, commute, delivery), `has_garage`, `updated_at` |
| `motorcycle` | `motorcycle_id` | `make`, `model`, `engine_cc`, `year`, `insured_value`, `has_tracker`, `updated_at` |
| `policy` | `policy_id` | `policyholder_id`, `motorcycle_id`, `start_date`, `end_date`, `status` (active, cancelled, expired), `sales_region`, `broker_id`, `premium`, `updated_at` |
| `device` | `device_id` | `policy_id`, `valid_from`, `valid_to`, `app_version`, `updated_at` |

Endossos simulados: mudança de endereço/CEP (atualiza `policyholder` e a `sales_region` da apólice), troca de moto (nova `motorcycle` e `policy.motorcycle_id` atualizado), cancelamento, renovação ou expiração no fim da vigência.

Datas (`birth_date`, `start_date`, …) são texto ISO `AAAA-MM-DD`.

### Telemetria

| Campo | Tipo | Descrição |
|---|---|---|
| `device_id` | string | dispositivo (app) do segurado |
| `event_ts` | string ISO-8601 UTC | instante da leitura |
| `lat`, `lon` | double | posição GPS |
| `gps_accuracy_m` | double | precisão reportada pelo GPS |
| `speed_kmh` | double | velocidade |
| `accel_x`, `accel_y`, `accel_z` | double | acelerômetro (m/s²): longitudinal, lateral, vertical |
| `sampling_rate_hz` | double | taxa de amostragem do app |
| `app_version` | string | versão do app (`3.4.0` a 0,1 Hz, `4.1.0` a 0,2 Hz) |

### Sinistros

| Campo | Descrição |
|---|---|
| `claim_id` | chave |
| `policy_id` | apólice |
| `occurrence_date` | data da ocorrência |
| `claim_type` | collision, theft, third_party |
| `amount` | valor (BRL) |
| `status` | open |

## Catálogo de ruído

O ruído é injetado de propósito: cada tipo é um problema real que a pipeline precisa resolver.

| Ruído | Onde | O que simula | Tratamento (Fase 2) |
|---|---|---|---|
| Salto de GPS | telemetria, por ponto | sinal ruim (túnel, prédios): posição 1–5 km fora, `gps_accuracy_m` ≥ 100 | expectation `gps_accurate` (warn); fora da distância e contado em `trips.gps_outliers` |
| Perda de sinal | telemetria, por viagem | bloco de 30–300 s sem leituras | a viagem só fecha após 10 min sem movimento |
| Cauda parada | telemetria, por viagem | moto desligada com app ativo: 2–10 min parados | a viagem termina no último ponto em movimento |
| Duplicata | telemetria, por linha | reenvio do mesmo ponto | dedup por (`device_id`, `event_ts`) em `telemetry_clean` |
| Fora de ordem | telemetria, por linha | linhas fora de sequência no arquivo | ordenação por `event_ts` na segmentação |
| Campo corrompido | telemetria, por linha | campo numérico nulo ou `"N/A"` | schema explícito: `"N/A"` vira `null` e o original vai para `_rescued_data` (expectation `parsed_cleanly`, warn); um campo que já chega `null` no JSON não deixa rastro em `_rescued_data` |
| Taxas de amostragem diferentes | telemetria | duas versões do app (0,1 e 0,2 Hz) | eventos e métricas por distância (Gold) |
| Chegada atrasada | telemetria e sinistros | 1, 2 ou 5 dias de atraso (5 > tolerância de 3 dias) | chegada > 3 dias → `telemetry_late_quarantine`; sinistros aceitos sempre |
| CPF inválido | cadastro | dígitos verificadores errados | expectation `valid_cpf` (warn) em `policyholder_history` |
| E-mail nulo | cadastro | contato ausente | expectation `has_email` (warn) |

## Bronze (`bronze.raw_*`)

Uma streaming table por entidade do landing (`raw_policyholder`, `raw_motorcycle`, `raw_policy`, `raw_device`, `raw_telemetry`, `raw_claim`), ingerida pelo Auto Loader com o schema do contrato acima. Além dos campos do arquivo:

| Coluna | Descrição |
|---|---|
| `_source_file` | caminho do arquivo de origem |
| `_arrival_date` | data de chegada (pasta `date=`) |
| `_ingested_at` | momento da ingestão |
| `_rescued_data` | JSON com os valores que não couberam no tipo declarado (ou `null`) |

## Silver

| Tabela | Tipo | Grão / chave | Origem |
|---|---|---|---|
| `telemetry_clean` | streaming table, clusterizada por `event_date` | (`device_id`, `event_ts`) | `raw_telemetry` com chegada ≤ 3 dias, deduplicada |
| `telemetry_late_quarantine` | streaming table | linha recebida | `raw_telemetry` com chegada > 3 dias (não entra no score) |
| `policyholder_history`, `motorcycle_history`, `policy_history`, `device_history` | AUTO CDC SCD2 | uma linha por versão da chave; versão atual com `__END_AT IS NULL` | `raw_*` ordenado por `updated_at` |
| `claims` | AUTO CDC SCD1 | `claim_id` | `raw_claim` (última entrega, ordenada por `_arrival_date` e `_ingested_at`) |
| `trips` | Delta, job `ridescore_silver_trips` | `trip_id` | `telemetry_clean`, recalculada por janela de dias |
| `riding_events` | Delta, job `ridescore_silver_trips` | `event_id` | idem |

As colunas de metadados do Bronze não vão para os históricos nem para `claims`. Datas e horários ilegíveis viram `null` (`try_to_timestamp` / `try_cast`), sem falhar a atualização. A pipeline e o job de viagens usam fuso UTC.

Colunas adicionadas: em `telemetry_clean`, `event_ts` vira timestamp e são incluídos `event_date` (UTC) e `lateness_days`. Nos históricos, datas viram `DATE` e o `policyholder_history` ganha `cpf_valid`. Por enquanto, `policyholder_history` traz a PII como chegou; a separação fica para a fase de governança.

Os `*_history` são o histórico limpo de cada entidade, não dimensões de consumo: as dimensões do modelo dimensional (sem PII, com os atributos de análise) ficam na Gold e são construídas a partir deles.

### `trips`

| Coluna | Descrição |
|---|---|
| `trip_id` | `{device_id}-{início AAAAMMDDTHHMMSS}` |
| `device_id`, `event_date` | dispositivo e dia (UTC) do início |
| `start_ts`, `end_ts`, `duration_s` | primeiro e último ponto em movimento |
| `distance_km` | soma das distâncias entre posições válidas |
| `n_points`, `gps_outliers` | pontos da viagem e quantos tinham posição inválida |
| `avg_speed_kmh`, `max_speed_kmh` | velocidade média e máxima |
| `app_version`, `sampling_rate_hz` | versão do app e taxa de amostragem |

### `riding_events`

| Coluna | Descrição |
|---|---|
| `event_id` | `{trip_id}-{tipo}-{HHMMSS}` |
| `trip_id`, `device_id`, `event_date` | viagem de origem |
| `event_type` | `harsh_brake` (accel_x ≤ −3,5 m/s²), `harsh_accel` (≥ 3,5), `sharp_turn` (\|accel_y\| ≥ 3,0), `speeding` (> 70 km/h) |
| `start_ts`, `end_ts`, `n_points` | pontos consecutivos do mesmo tipo formam um evento |
| `peak_value` | valor mais extremo do evento |

### Qualidade

O event log da pipeline fica em `ops.pipeline_event_log`; `ops.expectation_metrics` mostra, por atualização, quantas linhas passaram e falharam em cada expectation. A view é recriada pela tarefa `ops_views` do `ridescore_daily`. Uma regra cujo resultado é `null` conta como falha: `plausible_speed` e `gps_accurate` reprovam também os pontos com velocidade ou precisão nulas (campo corrompido), não só os valores fora da faixa.
