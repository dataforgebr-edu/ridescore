# ADR 0001 — Capacidades da plataforma (Databricks Free Edition)

- **Status:** aceito
- **Data:** 2026-12-09

## Contexto

O ridescore roda na Databricks Free Edition (serverless, um workspace, sem account console). Vários componentes do projeto — separação de ambientes, governança de dados pessoais, CI/CD e observabilidade — dependem de recursos que podem não estar disponíveis nessa edição. Antes de construir, cada recurso foi testado diretamente no workspace com `scripts/platform_validation.sql` e com o Databricks CLI (v1.28).

## Resultados

| Recurso | Disponível | Evidência | Alternativa / decisão |
|---|---|---|---|
| Múltiplos catálogos (storage padrão) | sim | `CREATE CATALOG ridescore_dev` / `ridescore_prod` | ambientes separados por catálogo |
| Column masks | sim | `ALTER COLUMN ... SET MASK` retornou `***` | — |
| Row filters | sim | `SET ROW FILTER` reduziu 2 → 1 linha | — |
| Tags de coluna | sim, com restrição | chave `pii` é **tag governada** com valores fixos (`email_address`, `phone_number`, `credit_card`, `ssn`); chaves livres são aceitas | usar tags governadas para tudo que alimenta políticas |
| Tag policies (tags governadas próprias) | sim | `tag-policies create-tag-policy` criou e removeu uma chave de teste | criar chaves próprias de classificação (Fase 4) |
| ABAC (`CREATE POLICY`) | sim | política de máscara por `has_tag_value('pii','ssn')` aplicada; condição com tag **não governada** é rejeitada (`Unknown tag policy key`) | ABAC entra no escopo principal da Fase 4 |
| System tables (`system.access.audit`, `system.lakeflow.jobs`, `system.billing.usage`) | sim | `SELECT` executado | observabilidade via system tables (Fase 6) |
| Grupos do workspace no Unity Catalog | **não** | grupo criado via API não existe como principal (`PRINCIPAL_DOES_NOT_EXIST`); `is_member`/`is_account_group_member` = false | personas como **service principals** (abaixo) |
| `is_account_group_member` para admins do workspace | não | retorna `false` para `admins`; `is_member('admins')` retorna `true` | funções de governança não dependem de grupos |
| Secret scopes | sim | escopo `ridescore` criado (mantido) | salt de pseudonimização em secret |
| Service principals + OAuth M2M | sim | SP criado, secret OAuth criado e removido, `GRANT` a SP aceito pelo Unity Catalog | CI autentica com SP; deploy de prod automatizável |

## Decisão

1. **Ambientes:** catálogos `ridescore_dev` e `ridescore_prod` no mesmo workspace.
2. **Governança:** column masks, row filters e **ABAC sobre tags governadas** fazem parte do escopo principal.
3. **Personas de acesso** (subscrição, atuária, ciência de dados, comercial): como grupos de conta não podem ser criados na Free Edition, cada persona é um **service principal**. Grants são feitos diretamente aos SPs, e as funções de máscara/filtro resolvem a persona por uma tabela de mapeamento (`governed.persona_members`: principal → persona) usando `current_user()`. Para demonstrar o efeito das políticas, as consultas de teste rodam autenticadas como cada SP.
4. **CI/CD:** GitHub Actions autentica com um service principal dedicado via OAuth M2M (`DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET`).
5. **Observabilidade:** system tables disponíveis; complementadas pelo event log das pipelines.

## Consequências

- O mapeamento persona → principal fica numa tabela versionada pelo projeto, em vez do provedor de identidade. Em uma conta paga, a troca para grupos de conta muda apenas a função de resolução de persona e os grants.
- A disponibilidade foi verificada nesta data; a Free Edition evolui, e o script de validação pode ser reexecutado a qualquer momento.
- Limites de cota (compute, uma pipeline ativa por tipo, tarefas concorrentes) não foram exercitados aqui e serão observados a partir da Fase 1.
