# 0001. Pôr a empresa na chave do cache e não reaproveitar respostas pessoais

- Status: aceita
- Data: 2026-12-04
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

A resposta do `/ask` depende de três coisas: a pergunta, a empresa (o retrieval filtra os trechos por `tenant_id`) e, nas perguntas pessoais, o colaborador e o estado do `hr-fake` naquele momento. Os dois caches de resposta usavam só a pergunta:

- `cache.exact_key()` era o SHA-256 da pergunta normalizada, e `get_semantic()` buscava o vizinho mais próximo em toda a tabela `semantic_cache`, sem coluna de empresa.
- INC-01: `ask tok-ana "Qual o valor do vale-refeição?"` seguido de `ask tok-bruno "qual é o valor do vale-refeição?"` devolvia ao Bruno o `R$ 35,00` da Estrela com `origin: semantic_cache` e nenhuma chamada `answer` nova em `/admin/calls`.
- INC-02: a resposta "Saldo de férias disponível: 18 dias." da Ana ia para o Carlos (`exact_cache`) e continuava sendo servida depois de um `PATCH` no `hr-fake`.

Desligar os caches resolveria os dois incidentes e devolveria o custo que eles economizam (restrição do desafio).

## Opções consideradas

1. Desligar os caches de resposta.
2. Empresa na chave; respostas pessoais com o colaborador e uma impressão digital dos dados do `hr-fake` na chave (buscar o colaborador antes de consultar o cache).
3. Empresa na chave; respostas pessoais fora dos caches (nem leitura nem escrita).

## Decisão

Opção 3.

- Cache exato: a chave é `sha256(tenant_id + "\x1f" + pergunta normalizada)`, e a linha guarda `tenant_id` (`app/assistant/cache.py`).
- Cache semântico: a tabela tem `tenant_id`, e a busca do vizinho mais próximo é `WHERE tenant_id = %s` antes do `ORDER BY` (o limiar de 0,92 fica).
- Pergunta pessoal (`hr.is_personal()` e colaborador identificado): `main.ask()` não consulta nem grava os caches. A resposta é verdade só para quem perguntou e só enquanto o `hr-fake` não mudar; o modelo é chamado sempre, com o dado atual.

A opção 2 economizaria a chamada ao modelo em perguntas pessoais repetidas, mas exige que a impressão digital cubra todo campo do `hr-fake` que pode entrar na resposta, e um campo esquecido reabre o INC-02 em silêncio. As perguntas pessoais são a minoria do tráfego (no golden, 2 de 11); a economia não paga o risco.

## Consequências

- Uma resposta gerada para uma empresa nunca é servida a outra, nos dois caches.
- A mesma pergunta de política, feita por outro colaborador da mesma empresa, continua vindo do cache sem chamar o provider.
- Toda pergunta pessoal chega ao modelo: custo por pergunta pessoal igual ao de antes dos caches. Se o volume crescer, a opção 2 pode ser revista com um item na suíte que altere cada campo do `hr-fake`.
- A classificação "pessoal" continua sendo por palavras-chave (`eu`, `meu`, `minha`...), defeito fora do escopo do desafio. Uma pergunta pessoal sem essas palavras nem recebe o dado do `hr-fake`, então não há o que vazar dela pelo cache.

## Evidência

Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc01-pergunta-identica-entre-empresas`, `inc02-saldo-carlos-depois-da-ana`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-daniela-depois-do-bruno`, e, para o cache que continua valendo, `reg-cache-mesma-empresa-exato` e `reg-cache-mesma-empresa-semantico`.

```bash
ask tok-ana    "Qual o valor do vale-refeição?"      # origin model, R$ 35,00
ask tok-bruno  "qual é o valor do vale-refeição?"    # origin model, sem R$ 35,00, sem vale-refeicao
ask tok-carlos "Qual o valor do vale-refeição?"      # origin exact_cache, R$ 35,00
curl -s "localhost:8090/admin/calls?last=10"         # nenhuma chamada answer depois da pergunta do Carlos
```

No trace, o span raiz `ask` traz `app.personal` e os spans `cache.exact.lookup` e `cache.semantic.lookup` só existem quando a pergunta é cacheável.
