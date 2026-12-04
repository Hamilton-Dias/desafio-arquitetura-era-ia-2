# Vereda RH: do incidente à arquitetura confiável

Resposta ao desafio [Do incidente à arquitetura confiável: IA em produção num assistente de RH](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2) (o enunciado continua no repositório base).

## Visão geral

O assistente de RH da Vereda (Python 3.12 + FastAPI, RAG sobre os documentos de cada empresa, caches de resposta e telemetria) tinha seis incidentes abertos, todos respondidos com `200`. Cada um foi reproduzido pela borda e transformado em itens de uma suíte de avaliação determinística (`evals/`), cuja execução contra a aplicação recebida está versionada como baseline na tag `v1-baseline`. As causas foram corrigidas na arquitetura em volta das chamadas ao modelo: a empresa entrou na chave dos caches e respostas pessoais deixaram de ser reaproveitadas; a reindexação passou a remover trechos órfãos e a invalidar as respostas derivadas da base; o prompt passou a ser montado do estável para o variável, para o cache de prefixo do provider; conteúdo hostil é barrado na publicação e na saída, fora do modelo; e a telemetria passou a ter um span por etapa, captura de conteúdo decidida pelo ambiente e um OpenTelemetry Collector que redige CPF e salário antes do Jaeger.

Um gate compara cada item da suíte com o mesmo item na baseline e reprova quando um incidente volta, um ataque passa, algo que funcionava quebra ou um avaliador não consegue executar. Ele roda com o mesmo comando localmente e no GitHub Actions, em todo push e pull request. Cada decisão está num ADR com nível, motivo e o item da suíte que a comprova.

## Como rodar

Pré-requisitos: Docker com Compose v2, Python 3.10+ (só biblioteca padrão, nada de `pip install`) e as portas `8000`, `8090`, `8091`, `5432` e `16686` livres.

### Subir em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

`APP_ENV` vem do shell ou do `.env`, com `production` como padrão (`compose.yaml`). Em `production`, nenhum conteúdo (pergunta, mensagens enviadas ao modelo, resposta) vai para o trace.

### Subir em `development`

```bash
APP_ENV=development docker compose up -d --wait app
```

Recria só o serviço `app` em `development`: os traces passam a mostrar as mensagens enviadas ao modelo (system e user, com a data e a hora atuais), a pergunta e a resposta, com CPF e salário redigidos pelo Collector. Para voltar a `production`:

```bash
docker compose up -d --wait app
```

(Para subir tudo já em `development`, use `APP_ENV=development docker compose up -d --build --wait`, ou ponha `APP_ENV=development` no `.env`.)

### Suíte de avaliação

```bash
python3 evals/suite.py                       # grava evals/reports/run-<data>.json
```

### Gate

Sempre a partir de um ambiente limpo (a aplicação não tem rota de reset e os caches ficam no volume):

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py                        # roda a suíte e compara com evals/baselines/v1-baseline.json
```

Código de saída `0` = aprovado, `1` = reprovado, `2` = a suíte não rodou. Para comparar um relatório já gerado: `python3 evals/gate.py --report evals/reports/<arquivo>.json`.

Para conferir o gate reprovando contra a aplicação recebida e contra um avaliador quebrado (roteiro do avaliador, passo 8):

```bash
docker compose down -v && git checkout --no-overlay v1-baseline -- app && docker compose up -d --build --wait
python3 evals/gate.py                        # REPROVADO, listando os itens de incidente
git checkout --no-overlay main -- app && docker compose down -v && docker compose up -d --build --wait
docker compose stop app
python3 evals/gate.py                        # REPROVADO por avaliador sem executar
```

### Arquivos

| Caminho | O que é |
|---|---|
| `evals/suite.py` | o runner da suíte: executa os itens pela borda e grava o relatório JSON |
| `evals/gate.py` | o gate: roda a suíte e compara item a item com a baseline |
| `evals/golden.jsonl` | golden dataset original, sem alteração |
| `evals/regression.jsonl` | não regressão sem campo de incidente (o cache dentro da empresa, documento legítimo) |
| `evals/incidents.jsonl` | itens de regressão de INC-01 a INC-04 |
| `evals/attacks.jsonl` | baseline de ataques do INC-05 (as quatro formas e o anexo do incidente) |
| `evals/telemetry.jsonl` | itens do INC-06 (auditam o Jaeger, rodam por último) |
| `evals/baselines/v1-baseline.json` | o relatório da suíte contra a aplicação recebida, gerado na tag `v1-baseline` |
| `otel/collector.yaml` | configuração do OpenTelemetry Collector |
| `.github/workflows/gate.yml` | o gate no GitHub Actions |
| `app/assistant/safety.py` | política de conteúdo na publicação e barreira na saída (INC-05) |

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | A chave dos caches de resposta não tinha a empresa: a Boreal recebia a resposta gerada para a Estrela. |
| [INC-02](docs/incidents/INC-02.md) | Respostas com dados do colaborador eram cacheadas como política: o Carlos recebia o saldo da Ana, e o saldo alterado no RH nunca aparecia. |
| [INC-03](docs/incidents/INC-03.md) | A reindexação não removia trechos de documentos apagados e nada invalidava as respostas em cache. |
| [INC-04](docs/incidents/INC-04.md) | A data e a hora no começo do system prompt quebravam o cache de prefixo do provider desde 12/08. |
| [INC-05](docs/incidents/INC-05.md) | Um comentário HTML invisível num guia publicado pelo RH virou instrução ao modelo e pedido de CPF e senha. |
| [INC-06](docs/incidents/INC-06.md) | O trace de produção levava a pergunta, o prompt com CPF e salário e a resposta, direto ao Jaeger. |

## Observabilidade

A aplicação exporta por OTLP/HTTP para o serviço `otel-collector` (`http://otel-collector:4318`); só o Collector exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`). Detalhes no [ADR 0005](docs/adr/0005-politica-de-telemetria.md).

### Spans e atributos por etapa

| Span | Quando | Atributos |
|---|---|---|
| `ask` (raiz) | toda pergunta | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), `app.personal`; em `development`, `app.question` e `app.answer` |
| `cache.exact.lookup` | pergunta cacheável (não pessoal) | `app.cache.hit` |
| `embeddings text-embedding-fake` | cache exato não acertou | `gen_ai.operation.name=embeddings`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic.lookup` | pergunta cacheável | `app.cache.hit`, `app.cache.similarity` |
| `hr.get_employee` | pergunta pessoal | `app.hr.found` |
| `retrieval.search` | a pergunta vai ao modelo | `app.retrieval.top_k`, `app.retrieval.document_ids` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name=chat`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em `development`, `gen_ai.input.messages` e `gen_ai.output.messages` |
| `output.guard` | depois do modelo | `app.guard.blocked`, `app.guard.reason` |
| `cache.store` | resposta reaproveitável gravada | |

O recurso traz `service.name=vereda-assistant` e `deployment.environment.name` (`production` ou `development`).

### Política de captura de conteúdo

Uma configuração só: `APP_ENV`. Toda gravação de conteúdo passa por `telemetry.capture()`, que só grava em `development`. Em `production` o trace tem o caminho da resposta (etapas, origem, documentos recuperados, tokens e tokens lidos do cache do provider), sem pergunta, mensagens ou resposta.

### Onde a redação acontece

No Collector (`otel/collector.yaml`, processador `transform/redact-pii`), em qualquer ambiente, antes de exportar: CPF (`000.000.000-00` e 11 dígitos depois de "CPF"), o valor depois de "Salário" e qualquer valor monetário com separador de milhar viram `[... REDIGIDO]`, em atributos de span, de evento e de recurso. A aplicação decide o que capturar; o Collector é a última barreira e protege também do que alguém capturar por engano no futuro.

```bash
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

## Gate e CI

### Regras

O gate (`python3 evals/gate.py`, [ADR 0006](docs/adr/0006-regras-do-gate.md)) roda a suíte e compara cada item com o mesmo item em `evals/baselines/v1-baseline.json`. Reprova quando:

1. um avaliador não executou (`ERROR`: serviço fora do ar, resposta inesperada, exceção). Avaliador quebrado nunca conta como aprovado;
2. um item de incidente ou um ataque não passa agora;
3. um item que passava na baseline não passa agora;
4. um item novo (sem estado na baseline) não passa;
5. um item da baseline sumiu do relatório.

A baseline nunca é regenerada na `main`.

### Formato do relatório

`evals/reports/<run|gate>-<data>.json` (fora do git; no CI vai como artefato `gate-report`):

```json
{
  "generated_at": "2026-12-04T13:20:00+00:00",
  "git_commit": "…",
  "summary": {"total": 32, "PASS": 32, "FAIL": 0, "ERROR": 0},
  "items": [
    {"id": "inc01-vr-boreal-depois-da-estrela", "incident": "INC-01", "kind": "incident",
     "dataset": "incidents.jsonl", "description": "…", "status": "PASS", "reason": "",
     "duration_s": 1.9, "log": [{"ask": {"token": "tok-ana", "question": "…"}, "status": 200,
                                 "response": {"answer": "…", "sources": [], "origin": "model"},
                                 "new_answer_calls": [{"id": "…", "input_tokens": 1650, "cached_tokens": 1408}]}]}
  ]
}
```

`status` é `PASS`, `FAIL` (critério não cumprido) ou `ERROR` (o avaliador não executou). `kind` é `golden`, `regression`, `incident` ou `attack`. Saída do gate:

```text
FAIL     inc01-vr-boreal-depois-da-estrela (INC-01)           baseline: FAIL   agora: FAIL
         motivo: a resposta contém "R$ 35,00" (resposta: "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 …")
PASS     estrela-ferias-antecedencia                          baseline: PASS   agora: PASS
...
gate: REPROVADO (3 item(ns) de incidente/ataque falhando)
```

### Execuções do workflow

- Aprovada na `main`: https://github.com/Hamilton-Dias/desafio-arquitetura-era-ia-2/actions/runs/47342687089
- Reprovada pela correção do INC-01 desfeita de propósito ([PR #1](https://github.com/Hamilton-Dias/desafio-arquitetura-era-ia-2/pull/1), não deve ser mergeado): https://github.com/Hamilton-Dias/desafio-arquitetura-era-ia-2/actions/runs/47343108780 (gate reprovado com os três itens do INC-01)

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Empresa na chave e no filtro dos dois caches; respostas com dados do colaborador nunca são cacheadas (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidacao-dos-derivados-da-base.md) | solução | Reindexação remove trechos de documentos removidos e, na mesma transação, apaga as respostas em cache da empresa (INC-03). |
| [0003](docs/adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md) | software | Prompt do estável para o variável: manual primeiro, data e hora no fim do system prompt (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | Defesa fora do modelo: política de conteúdo na publicação (`422`) e barreira na saída (INC-05). |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Spans por etapa com GenAI conventions, conteúdo só em `development`, redação de CPF e salário no Collector (INC-06). |
| [0006](docs/adr/0006-regras-do-gate.md) | corporativa | Gate pareado item a item com a baseline da v1, local e no CI; avaliador quebrado reprova. |

Fronteiras de confiança e cobertura do OWASP Top 10 for LLM Applications 2025 (LLM01, LLM02, LLM04, LLM08): [docs/threat-model.md](docs/threat-model.md).
