# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato original: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=4"
```

## O que foi observado

```json
[{"task":"answer","input_tokens":1643,"cached_tokens":0,"output_tokens":41,"cost_usd":0.0045175,"duration_ms":1368},
 {"task":"embed", ...},
 {"task":"answer","input_tokens":1657,"cached_tokens":0,"output_tokens":35,"cost_usd":0.0044925,"duration_ms":1314},
 {"task":"embed", ...}]
```

As duas chamadas `answer` compartilham cerca de 1.500 tokens de instruções idênticas (o manual do assistente), mas `cached_tokens` é `0` nas duas: toda a entrada é cobrada a preço cheio (US$ 2,50/M em vez de 0,25/M) e conta na latência (0,4 ms por token fora do cache).

`app/CHANGELOG.md`, 2026-08-12: "O assistente passa a receber a data e a hora atuais no início das instruções do modelo." A data do salto da fatura no relato é a mesma (12/08).

## Causa

`app/assistant/prompt.py`:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache do provider é por prefixo. Com a data e a hora (com segundos e microssegundos) na primeira linha do system prompt, duas chamadas divergem já nos primeiros caracteres, e nenhuma chega aos 1.024 tokens de prefixo comum. As taxas de acerto dos caches da aplicação não mudaram (o suporte confirmou); o que mudou foi o cache do provider, que quebrou em silêncio.

## Correção

[ADR 0003: estrutura do prompt para o cache do provider](../adr/0003-estrutura-do-prompt-para-o-cache-do-provider.md). O conteúdo estável vem primeiro e o variável depois: o manual abre o system prompt, a data e a hora fecham. A feature de 12/08 continua: toda chamada recebe a data e a hora atuais.

## Itens da suíte

- `inc04-prefixo-no-cache-do-provider` (a segunda chamada `answer` tem `cached_tokens >= 1024`)
- `inc06-captura-de-conteudo-por-ambiente`, rodado em `development`, confere que as mensagens enviadas ao modelo continuam trazendo "Data e hora atual"
