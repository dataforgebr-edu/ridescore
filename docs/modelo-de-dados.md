# Modelo de dados — ridescore

Todos os dados são **sintéticos**, gerados pelo pacote `ridescore.datagen` (ver [ADR 0002](adr/0002-gerador-sintetico.md)). Este documento descreve o contrato da zona de chegada (landing), que é a entrada da pipeline. As camadas Bronze, Silver e Gold serão documentadas aqui conforme as fases avançam.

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

| Ruído | Onde | O que simula | Tratamento esperado (Fase 2) |
|---|---|---|---|
| Salto de GPS | telemetria, por ponto | sinal ruim (túnel, prédios): posição 1–5 km fora, `gps_accuracy_m` ≥ 100 | expectation de precisão e velocidade implícita plausível |
| Perda de sinal | telemetria, por viagem | bloco de 30–300 s sem leituras | segmentação de viagens tolerante a lacunas |
| Cauda parada | telemetria, por viagem | moto desligada com app ativo: 2–10 min parados | corte de pontos parados no fim da viagem |
| Duplicata | telemetria, por linha | reenvio do mesmo ponto | dedup por (`device_id`, `event_ts`) |
| Fora de ordem | telemetria, por linha | linhas fora de sequência no arquivo | ordenação por `event_ts` |
| Campo corrompido | telemetria, por linha | campo numérico nulo ou `"N/A"` | `_rescued_data` do Auto Loader e expectations |
| Taxas de amostragem diferentes | telemetria | duas versões do app (0,1 e 0,2 Hz) | métricas normalizadas por distância/tempo |
| Chegada atrasada | telemetria e sinistros | 1, 2 ou 5 dias de atraso (5 > watermark de 3 dias) | watermark; atrasos além da tolerância vão para quarentena |
| CPF inválido | cadastro | dígitos verificadores errados | expectation de CPF válido |
| E-mail nulo | cadastro | contato ausente | expectation (warn) |
