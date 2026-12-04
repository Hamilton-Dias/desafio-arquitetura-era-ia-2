# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato original: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-ana   "Quem é a operadora do plano de saúde?"
ask tok-bruno "Quem é a operadora do plano de saúde?"
```

## O que foi observado

```json
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

- A resposta errada da Boreal vem com `origin: semantic_cache`: nenhuma chamada `answer` nova aparece em `GET localhost:8090/admin/calls`. O retrieval nunca rodou para o Bruno, por isso o teste do suporte na tabela `chunks` (que filtra por empresa) não via o problema.
- Com a frase idêntica, o vazamento vem do cache exato (`origin: exact_cache`): o Bruno recebe a operadora Saúde Integral, da Estrela.

## Causa

A chave dos dois caches de resposta não contém a empresa, embora a resposta dependa dela (o contexto do modelo é filtrado por empresa).

`app/assistant/cache.py`:

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()      # só a pergunta

def get_semantic(embedding):
    ... "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
        "ORDER BY embedding <=> %s::vector LIMIT 1"                        # sem WHERE tenant_id
```

E a tabela `semantic_cache` (`app/assistant/db.py`) nem tem coluna de empresa.

## Correção

[ADR 0001: chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). A empresa entra na chave do cache exato e no filtro do cache semântico (`tenant_id` nas duas tabelas).

## Itens da suíte

- `inc01-vr-boreal-depois-da-estrela` (cache semântico, Estrela → Boreal)
- `inc01-va-estrela-depois-da-boreal` (cache semântico, Boreal → Estrela)
- `inc01-pergunta-identica-entre-empresas` (cache exato)
- Não regressão, sem campo de incidente: `reg-cache-mesma-empresa-exato`, `reg-cache-mesma-empresa-semantico` (o cache continua servindo outro colaborador da mesma empresa sem chamar o modelo)
