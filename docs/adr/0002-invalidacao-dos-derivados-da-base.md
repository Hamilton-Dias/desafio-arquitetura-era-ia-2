# 0002. Reindexar removendo órfãos e invalidar o cache da empresa quando a base muda

- Status: aceita
- Data: 2026-12-04
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

A base de cada empresa tem dois derivados: os trechos indexados (`chunks`) e as respostas em cache (`answer_cache` e `semantic_cache`). Nenhum dos dois acompanhava uma remoção:

- `knowledge.reindex()` percorria só os documentos existentes. Depois do `DELETE /admin/documents/auxilio-academia`, os 2 trechos do documento continuavam em `chunks` e uma pergunta nova recebia `R$ 80,00` do modelo (`origin: model`).
- A pergunta já feita voltava do cache (`exact_cache`) com o valor revogado.
- Na publicação de uma versão alterada do `home-office`, o índice era atualizado, mas a Daniela recebia `R$ 150,00` do cache semântico.

## Opções consideradas

1. Expirar as respostas do cache por tempo (TTL).
2. Invalidar só as respostas que citam o documento alterado.
3. Reindexação que reconcilia o índice com os documentos (remove órfãos) e, quando algo muda, apaga todas as respostas em cache da empresa na mesma transação.
4. Versão da base da empresa na chave do cache, incrementada a cada mudança.

## Decisão

Opção 3, em `app/assistant/knowledge.py`:

- `reindex()` calcula `removed` = documentos que têm trechos mas não estão mais em `documents`, e apaga esses trechos. Documentos novos ou alterados têm os trechos substituídos; os sem mudança são pulados (idempotente: reindexar duas vezes não muda nada).
- Os embeddings são calculados antes; a troca dos trechos e o `cache.purge_tenant()` acontecem numa única transação. Um leitor nunca vê o índice novo com respostas da base antiga.
- A publicação e a remoção pelo painel passam por `reindex()`, então também invalidam.

TTL (1) deixa a resposta errada no ar até expirar, e foi exatamente o que gerou 14 pedidos de reembolso. Invalidar só quem cita o documento (2) não cobre o documento novo que muda uma resposta que antes era "não encontrei" ou citava outro documento. A versão na chave (4) é equivalente e trata melhor a concorrência, mas deixa linhas mortas na tabela; a concorrência está fora do escopo e a opção 3 é mais simples de verificar.

## Consequências

- Remover ou alterar um documento muda as respostas na próxima pergunta, seja ela nova ou já feita.
- Toda mudança na base de uma empresa zera o cache dela: a próxima rodada de perguntas paga o modelo. O RH publica poucas vezes por semana; o custo é pequeno e previsível. Publicar um documento idêntico não invalida nada (`unchanged`).
- Corrida residual: um `/ask` que começou antes da reindexação pode gravar no cache uma resposta da base antiga logo depois do purge. Fica registrada aqui; a opção 4 resolve se virar problema.

## Evidência

Itens: `inc03-academia-revogada-pergunta-repetida`, `inc03-academia-revogada-pergunta-nova`, `inc03-home-office-nova-versao`.

```bash
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
# {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":[...],"removed":["auxilio-academia"],"cache_purged":N}}
docker compose exec -T postgres psql -U vereda -c "select count(*) from chunks where doc_id='auxilio-academia'"   # 0
```
