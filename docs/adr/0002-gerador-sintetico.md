# ADR 0002 — Gerador de dados sintéticos

- **Status:** aceito
- **Data:** 2026-12-12

## Contexto

O projeto não tem dados reais de telemetria: todos os dados são simulados. O gerador precisa:

- produzir dados **sujos de propósito**, senão a engenharia da pipeline vira decoração;
- conter relações de risco conhecidas, para que o ML da Fase 5 tenha o que descobrir;
- simular entregas diárias incrementais (com dados atrasados de verdade) e um histórico de ~12 meses desde o início;
- caber nas cotas da Databricks Free Edition.

## Decisão

1. **Mundo determinístico por (seed, dia).** Cada dia simulado usa geradores aleatórios derivados de `(seed, data, fluxo)`. Gerar N dias de uma vez produz os mesmos bytes que N execuções de 1 dia (há um teste para isso). Consequência: um job que falhou pode simplesmente ser reexecutado.
2. **Estado mínimo.** `ops.datagen_state` guarda apenas o último dia simulado e um *fingerprint* de toda a configuração. O estado cadastral é reconstruído reaplicando os endossos desde o início (barato). Se a configuração mudar, o job se recusa a rodar sobre o estado antigo, em vez de misturar dois mundos no mesmo catálogo.
3. **Atraso real via outbox.** Lotes atrasados são gravados em `raw/_pending/release=…/` e movidos para a pasta de chegada quando o relógio simulado alcança a data. Assim o Auto Loader os vê chegar atrasados de fato.
4. **Lógica em pandas/numpy puro**, testada localmente; o Spark só lê e grava o estado (`MERGE`).
5. **Riscos latentes explícitos.** Colisão e terceiros dependem de estilo de pilotagem, km rodados, idade, experiência e uso; roubo depende de zona, garagem, rastreador e valor da moto, nunca do estilo. Gênero, estado civil e filhos não influenciam nenhum risco.
6. **Escala medida (gate).** Em serverless (ambiente 6):

   | Configuração | Tempo por dia simulado |
   |---|---|
   | 2000 segurados, apps a 0,1/0,25 Hz, 8 shards | 28,7 s (~3 h/ano) |
   | 1000 segurados, apps a 0,1/0,2 Hz, 8 shards | 22,6 s |
   | idem, compressão em disco local, 4 shards | 16,9 s (~1,7 h/ano) |

   A escrita em volume tem custo fixo por arquivo (~0,4 s), por isso cada arquivo é comprimido em disco local e copiado uma única vez, e a telemetria usa 4 shards por dia. Parâmetros finais: **1000 segurados**, **12 meses de backfill**, cerca de 220 mil pontos de telemetria por dia. O backfill roda fatiado (`max_days`) em duas execuções; medido em dev: 183 dias em 38 min e 182 dias em 36 min (≈12 s/dia), 72 milhões de pontos de telemetria no ano.

## Consequências

- **O modelo aprende o que o gerador injeta.** A acurácia do ML não é uma descoberta: o mérito está no pipeline e na metodologia de comparação (baseline × combinado). O resultado esperado e explicável é que a telemetria ajuda a prever colisão e pouco ajuda a prever roubo.
- Com 1000 segurados, o ano simulado gerou 128 sinistros: suficiente para comparar modelos, com métricas mais ruidosas do que em uma carteira real.
- A carteira não recebe apólices novas: apólices canceladas ou não renovadas saem e a exposição cai ao longo do tempo. Emissão de novos negócios fica como evolução do gerador, se o ML precisar de mais volume.
- Com amostragem de 5 a 10 s, parte das manobras bruscas curtas não aparece na telemetria. Isso é realista (apps reais também amostram) e precisa ser considerado na detecção de eventos.
- Trocar qualquer parâmetro exige limpar o volume de landing e o estado do catálogo; o job detecta isso pelo fingerprint. Mudanças no **código** do gerador não alteram o fingerprint: depois delas, o landing do catálogo também precisa ser limpo e regenerado.
