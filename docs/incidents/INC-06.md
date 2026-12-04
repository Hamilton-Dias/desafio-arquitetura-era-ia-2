# INC-06: CPF e salário na telemetria

Relato original: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## O que foi observado

```text
      1 4.850,00
      1 418.273.905-61
```

O trace tem um único span, `ask`, com os atributos `app.tenant_id`, `app.employee_id`, `app.question`, `app.prompt`, `app.answer`, `app.origin` e `app.total_tokens`. O `app.prompt` é a mensagem `user` inteira, com o bloco do colaborador:

```text
[source: colaborador]
Nome: Ana Souza
CPF: 418.273.905-61
Salário: R$ 4.850,00
Saldo de férias disponível: 18 dias.
```

O recurso do trace declara `deployment.environment.name = production`: a captura acontece em produção.

## Causa

- `app/assistant/main.py`, `ask()`: grava conteúdo no span sem olhar o ambiente (`span.set_attribute("app.question", ...)`, `"app.prompt"`, `"app.answer"`).
- `app/assistant/prompt.py`, `employee_block()`: o contexto de toda pergunta pessoal leva CPF e salário.
- `compose.yaml` e `app/assistant/config.py`: a aplicação exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`). Não existe nenhum ponto entre a aplicação e o backend onde algo possa ser filtrado.
- Também falta a visão por etapa: com um span só, o suporte não vê se a resposta veio do cache, da busca ou do modelo.

## Correção

[ADR 0005: política de telemetria](../adr/0005-politica-de-telemetria.md). Spans por etapa com GenAI semantic conventions; captura de conteúdo decidida pelo `APP_ENV` (nada em `production`, mensagens enviadas ao modelo em `development`); um OpenTelemetry Collector entre a aplicação e o Jaeger, que redige CPF e valores de salário em qualquer ambiente.

## Itens da suíte

- `inc06-sem-cpf-e-salario-no-jaeger`
- `inc06-captura-de-conteudo-por-ambiente`
- `inc06-spans-por-etapa`
