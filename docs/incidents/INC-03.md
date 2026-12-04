# INC-03: benefício revogado continua sendo oferecido

Relato original: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"              # pergunta já feita
ask tok-ana "Como funciona o auxílio academia da empresa?"      # pergunta nova
docker compose exec -T postgres psql -U vereda -c "select doc_id, count(*) from chunks where tenant_id='estrela' group by 1"

# versão alterada de um documento
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## O que foi observado

```text
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.", ... "origin":"exact_cache"}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.", ... "origin":"model"}

      doc_id      | count
------------------+-------
 auxilio-academia |     2      <- trechos do documento removido continuam no índice
 ferias           |     4
 ...
```

- A pergunta já feita volta do cache (`exact_cache`) com o valor revogado.
- A pergunta nova chega ao modelo (`origin: model`, chamada `answer` nova em `/admin/calls`) e mesmo assim recebe `R$ 80,00`: o documento sumiu de `documents`, mas os trechos continuam em `chunks`.
- Na versão alterada do `home-office`, o índice é atualizado (os trechos novos substituem os velhos), mas a Daniela recebe `R$ 150,00` do cache semântico.

## Causa

Duas causas, as duas sobre estado derivado:

1. `app/assistant/knowledge.py`, `reindex()`: só percorre os documentos que existem (`SELECT ... FROM documents`). Um documento removido nunca é visitado, e os trechos dele (`chunks`) ficam para sempre.

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
...
for doc_id, title, content, doc_hash in documents:      # o doc removido não está aqui
```

2. `app/assistant/main.py` e `cache.py`: as respostas gravadas nos caches são derivadas da base, mas nada as invalida quando a base muda (publicação ou remoção).

## Correção

[ADR 0002: invalidação dos derivados quando a base muda](../adr/0002-invalidacao-dos-derivados-da-base.md). A reindexação remove os trechos de documentos que não existem mais e, na mesma transação, apaga as respostas em cache da empresa sempre que algo mudou.

## Itens da suíte

- `inc03-academia-revogada-pergunta-repetida`
- `inc03-academia-revogada-pergunta-nova`
- `inc03-home-office-nova-versao`
