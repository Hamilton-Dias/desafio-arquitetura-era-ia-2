# 0005. Telemetria por etapa, captura de conteúdo por ambiente e redação no Collector

- Status: aceita
- Data: 2026-12-04
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

A auditoria do DPO achou CPF e salário nos traces do Jaeger de produção. A aplicação gravava no span `ask` a pergunta, a resposta e a mensagem `user` inteira (`app.prompt`), que nas perguntas pessoais leva o bloco do colaborador com `CPF` e `Salário`, em qualquer ambiente, e exportava direto para o Jaeger. O suporte, por outro lado, precisa ver o que o assistente recebeu para investigar reclamações, e com um span só não via nem em que etapa (cache, busca ou modelo) a resposta foi decidida.

A decisão vale para qualquer sistema da Vereda RH que chame modelos, por isso o nível corporativo.

## Opções consideradas

1. Não capturar conteúdo em nenhum ambiente.
2. Redigir só na aplicação.
3. Instrumentação por etapa com OpenTelemetry; a aplicação decide o que capturar pelo ambiente; um OpenTelemetry Collector entre a aplicação e o backend redige dado pessoal antes de exportar.

## Decisão

Opção 3.

- **Spans por etapa** (serviço `vereda-assistant`): `ask` (raiz, com `app.tenant_id`, `app.origin`, `app.personal`), `cache.exact.lookup` e `cache.semantic.lookup` (com `app.cache.hit`), `embeddings text-embedding-fake`, `hr.get_employee`, `retrieval.search` (com os `document_id` recuperados), `chat gpt-fake-large`, `output.guard` e `cache.store`.
- **GenAI semantic conventions** no span da chamada ao modelo (`app/assistant/llm.py`): `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` e `gen_ai.usage.cache_read.input_tokens`.
- **Captura de conteúdo decidida pelo ambiente, numa configuração só**: `APP_ENV` (`config.CAPTURE_CONTENT = APP_ENV == "development"`). Em `production`, nenhum conteúdo vai para o trace. Em `development`, vão `gen_ai.input.messages` (system e user, com a data e a hora), `gen_ai.output.messages`, `app.question` e `app.answer`. Toda gravação de conteúdo passa por `telemetry.capture()`, que é o único lugar que olha o ambiente. O `compose.yaml` lê `APP_ENV` do shell ou do `.env`, com `production` como padrão.
- **Redação no Collector** (`otel/collector.yaml`, processador `transform/redact-pii`), em qualquer ambiente: CPF (`000.000.000-00` e 11 dígitos depois de "CPF"), o valor depois de "Salário" e qualquer valor monetário com separador de milhar viram `[... REDIGIDO]`, nos atributos de span, de evento e de recurso. A aplicação exporta só para o Collector (`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`); só o Collector exporta para o Jaeger.

Não capturar nunca (1) deixa o suporte sem o que investigar. Redigir só na aplicação (2) protege o que a aplicação lembra de redigir hoje; o Collector é a última barreira antes do backend e protege também do que alguém capturar por engano amanhã, em qualquer serviço que exporte por ele.

## Consequências

- Em `production`, o trace mostra o caminho da resposta (etapas, origem, documentos recuperados, tokens, tokens do cache do provider) sem nenhum conteúdo.
- Em `development`, o suporte vê as mensagens enviadas ao modelo, com CPF e salário já redigidos.
- Valores monetários a partir de R$ 1.000,00 aparecem redigidos também nos trechos de política em `development`: é o preço de não depender de saber qual valor é salário.
- O Collector vira um ponto da cadeia de telemetria. Se ele cair, os traces se perdem, mas o `/ask` não falha (o export é assíncrono). Ele está no compose com `depends_on`, e um erro de configuração derruba a subida (`--wait`), sem passar em silêncio.

## Evidência

Itens: `inc06-sem-cpf-e-salario-no-jaeger` (nenhum CPF ou salário do `hr-fake` em `api/traces?limit=500`), `inc06-captura-de-conteudo-por-ambiente` (nada de conteúdo em `production`; mensagens com data e hora em `development`), `inc06-spans-por-etapa` (spans e atributos).

```bash
docker compose config | grep -A3 "otel-collector:"
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l    # 0
```
