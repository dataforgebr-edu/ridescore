# Notebooks de exploração

Cada fase do ridescore tem um notebook que registra **como se chegou ao código**: a descoberta dos dados ou da plataforma (etapa 2) e o protótipo das transformações (etapa 3), antes de virar pacote, testes e bundle.

| Notebook | Fase | Virou |
|---|---|---|
| [00_fase0_plataforma](00_fase0_plataforma.ipynb) | 0 — plataforma | ADR 0001, `platform_check.py` |

## Estrutura de todo notebook

1. **Cabeçalho**: pergunta, etapa, entradas, o que virou (links) e custo esperado.
2. **Setup**: a mesma célula serve para IDE e UI (ver abaixo).
3. **Descoberta**: uma pergunta por subseção → célula(s) → bloco **Achado** (o que a execução mostrou) com a **Decisão** que ele motivou.
4. **Protótipo**: o rascunho direto, em células, sobre uma amostra pequena; o que se aprendeu ao mexer nele.
5. **Do protótipo ao pacote**: importa a função do pacote e confere que responde igual ao protótipo; tabela célula → função → teste.
6. **Achados → decisões → artefatos**: rastreabilidade para ADRs, código e testes; o que ficou em aberto.

## Regras

- **O notebook importa do pacote, nunca copia.** Uma descoberta nova vira mudança no pacote, com teste; o notebook só a consome.
- **Amostra pequena sempre**: filtrar um device e um dia (ou um schema descartável) antes de qualquer `toPandas()`. Serverless consome a mesma cota pela IDE ou pela UI.
- **Somente o catálogo `ridescore_dev`.** O que for criado para testar vai num schema descartável, apagado no próprio notebook.
- **Sem saídas no git**: o hook `nbstripout` (pre-commit) limpa as células. Por isso os resultados importantes são escritos à mão nos blocos **Achado**.
- Nome: `NN_faseN_tema.ipynb`, em ordem de fase.

## Como rodar

- **Antigravity / VS Code**: `uv sync`, abra o notebook e escolha o kernel da `.venv`. O setup cria o `spark` via Databricks Connect (serverless) com o perfil de `DATABRICKS_CONFIG_PROFILE`. Breakpoints funcionam com *Debug Cell*.
- **UI do Databricks**: abra o notebook numa Git folder do repositório; o `spark` e o `display()` nativos são usados.
- **Sem abrir (verificação)**: `uv run jupyter-execute notebooks/00_fase0_plataforma.ipynb`.

Os notebooks não são publicados em prod (`sync.exclude` no target `prod` do `databricks.yml`).
