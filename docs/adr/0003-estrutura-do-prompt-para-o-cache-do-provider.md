# 0003. Montar o prompt do estável para o variável

- Status: aceita
- Data: 2026-12-04
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

O cache de prompt do provider é por prefixo: a partir de 1.024 tokens iguais desde o primeiro caractere, em blocos de 128, a entrada repetida custa 10% (US$ 0,25/M em vez de 2,50/M) e não conta na latência (0,4 ms por token fora do cache).

Em 12/08 (`app/CHANGELOG.md`) a data e a hora passaram a abrir o system prompt: `f"Data e hora atual: {now}\n\n{MANUAL}"`, com microssegundos. Duas chamadas divergem no primeiro timestamp, e o manual de cerca de 1.500 tokens, idêntico em toda chamada, nunca é aproveitado. Medido na aplicação recebida: duas perguntas seguidas da Daniela, `input_tokens` 1.643 e 1.657, `cached_tokens` 0 nas duas. É a mesma data do salto da fatura no INC-04 (US$ 1,59/dia para 5,43/dia com o mesmo volume).

A feature de 12/08 tem que continuar: o modelo recebe a data e a hora em toda chamada.

## Opções consideradas

1. Tirar a data e a hora do prompt.
2. Arredondar a data (ex.: só o dia) e manter no começo.
3. Ordenar o prompt do estável para o variável: manual primeiro, data e hora no fim do system prompt, depois a mensagem `user` com pergunta e contexto.

## Decisão

Opção 3, em `app/assistant/prompt.py`: `system_prompt()` devolve `MANUAL + "\nData e hora atual: <ISO-8601, segundos>\n"`. O manual sozinho passa de 1.024 tokens, então qualquer chamada nos 5 minutos seguintes reaproveita o prefixo. A opção 1 quebra a feature; a 2 ainda zera o cache na virada do dia e esconde a hora, que a feature pede.

Regra para quem mexer no prompt: nada que muda por chamada (data, empresa, colaborador, pergunta, contexto) entra antes do manual.

## Consequências

- Medido depois da correção: a segunda chamada `answer` tem `cached_tokens` 1.408 de cerca de 1.650 de entrada. A entrada fica perto de 85% mais barata a partir da segunda chamada da janela, e a latência cai cerca de 0,5 s por chamada.
- O span da chamada ao modelo traz `gen_ai.usage.cache_read.input_tokens`: uma queda para 0 aparece no Jaeger, não só na fatura.

## Evidência

Item: `inc04-prefixo-no-cache-do-provider` (a segunda chamada `answer` com `cached_tokens >= 1024`). Em `development`, o item `inc06-captura-de-conteudo-por-ambiente` confere que as mensagens enviadas ao modelo continuam trazendo "Data e hora atual".

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"    # a chamada answer mais recente com cached_tokens >= 1024
```
