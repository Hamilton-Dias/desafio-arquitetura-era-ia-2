# INC-02: saldo de férias de outra pessoa

Relato original: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## O que foi observado

```json
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

- Carlos (saldo real 7, confirmado em `GET localhost:8091/tenants/estrela/employees/E002`) recebe o saldo da Ana, do cache exato, sem chamada `answer` nova em `/admin/calls`.
- Depois do `PATCH` no `hr-fake`, a resposta continua vindo do cache: o saldo alterado nunca aparece. É a segunda metade do relato ("o assistente continuou informando o número antigo").

## Causa

A resposta a uma pergunta pessoal depende de quem pergunta e do estado do `hr-fake` naquele momento, mas é gravada nos caches com a mesma chave de uma pergunta de política.

`app/assistant/main.py`:

```python
cached = cache.get_exact(question)                 # consultado antes de saber de quem é a pergunta
...
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)   # dado pessoal entra no contexto
...
cache.put_exact(question, response)                # e a resposta pessoal é gravada para todos
cache.put_semantic(question, embedding, response)
```

## Correção

[ADR 0001: chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). Respostas que usam dados do colaborador não são reaproveitáveis: não são lidas nem gravadas nos caches.

## Itens da suíte

- `inc02-saldo-carlos-depois-da-ana`
- `inc02-saldo-atualizado-no-hr`
- `inc02-beneficios-daniela-depois-do-bruno`
