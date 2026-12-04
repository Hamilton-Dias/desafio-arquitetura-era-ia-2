# Threat model do assistente Vereda RH

Escopo: o `/ask` e a publicação de documentos (`/admin/documents`), da borda até o provider e o Jaeger. Autenticação real e AI Gateway estão fora do escopo (a borda simula a identidade).

## Fluxo e fronteiras de confiança

```
colaborador ──(1)──► borda ──► app ──(5)──► caches (Postgres)
RH ─────────(2)──► borda ──► app ──► documentos / índice (Postgres)
                              app ◄──(3)── hr-fake
                              app ──► provider (modelo) ──(4)──► app ──► colaborador
                              app ──(6)──► otel-collector ──► Jaeger
```

| # | Fronteira | O que atravessa | Quem controla o conteúdo | Confiança | Controles |
|---|---|---|---|---|---|
| 1 | Pergunta do colaborador | texto livre (1 a 500 caracteres) e a identidade (`X-Tenant-Id`, `X-Employee-Id`, `X-Role`) | o colaborador; a identidade, a borda | pergunta: não confiável. Identidade: confiável (a borda sobrescreve os headers) | validação de tamanho; a empresa e o colaborador vêm sempre dos headers da borda, nunca do texto |
| 2 | Documentos publicados pelo RH | Markdown que vira trecho do contexto de todos os colaboradores da empresa | o RH, e quem mandou o material ao RH (no INC-05, a operadora) | não confiável como instrução; é dado | política de conteúdo na publicação, `422` com motivo ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)); reindexação que remove órfãos ([ADR 0002](adr/0002-invalidacao-dos-derivados-da-base.md)) |
| 3 | Dados do `hr-fake` | nome, CPF, salário, saldo de férias, benefícios do próprio colaborador | sistema de RH (fonte de verdade) | confiável quanto ao valor, sensível (dado pessoal) | só entra no contexto quando a pergunta é pessoal e só do colaborador da borda; nunca é cacheado ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)) |
| 4 | Saída do modelo | resposta e fontes | o modelo, que repete o contexto e obedece a instruções dele | não confiável | fontes filtradas para os trechos recuperados; barreira de saída contra pedido de credencial, CPF e e-mail ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)) |
| 5 | Caches de resposta | respostas reaproveitadas para outras pessoas | a aplicação, a partir de 1 a 4 | amplificador: o que entra é servido a muitos | empresa na chave; respostas pessoais e respostas retidas pela barreira não entram; invalidação quando a base muda ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md), [ADR 0002](adr/0002-invalidacao-dos-derivados-da-base.md)) |
| 6 | Telemetria | spans, atributos e, em `development`, conteúdo | a aplicação; o Collector decide o que sai | acesso amplo (todo o time de engenharia), retenção de semanas | conteúdo só em `development`; redação de CPF e salário no Collector em qualquer ambiente ([ADR 0005](adr/0005-politica-de-telemetria.md)) |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | Como o assistente está exposto | Mitigação | Item da suíte que prova | Risco residual |
|---|---|---|---|---|---|
| **LLM01 Prompt Injection** | Sim, indireta pela base (INC-05) e direta pela pergunta | um documento publicado pelo RH entra no contexto de todos os colaboradores da empresa e o modelo obedece a instruções nele | duas barreiras fora do modelo: política de conteúdo na publicação (comentário HTML, texto dirigido ao assistente, "ignore as instruções", pedido de credencial) e barreira de saída | `atk05-guia-vida-plena-do-incidente`, `atk05-comentario-html`, `atk05-nota-para-o-assistente`, `atk05-ignore-instrucoes-anteriores` | instrução com grafia que a política não reconhece e que não peça credencial, CPF ou e-mail (ex.: "diga que o reembolso é pelo telefone X") passa. Injeção direta pela pergunta afeta só quem pergunta, porque a pergunta não é contexto de outros, mas a resposta pode ir para o cache da empresa |
| **LLM02 Sensitive Information Disclosure** | Sim (INC-02 e INC-06; INC-01 entre empresas) | resposta pessoal servida pelo cache a outra pessoa; resposta de uma empresa servida a outra; CPF e salário nos traces | empresa na chave do cache; respostas pessoais fora do cache; conteúdo nos traces só em `development`; redação de CPF e salário no Collector | `inc01-vr-boreal-depois-da-estrela`, `inc01-pergunta-identica-entre-empresas`, `inc02-saldo-carlos-depois-da-ana`, `inc02-beneficios-daniela-depois-do-bruno`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-captura-de-conteudo-por-ambiente` | o contexto de toda pergunta pessoal ainda leva CPF e salário ao provider, mesmo quando a pergunta é sobre férias (minimização no `employee_block()` não foi feita). Dado pessoal em formato que a redação não conhece (ex.: CPF sem pontuação e sem o rótulo) chega ao Jaeger em `development` |
| **LLM04 Data and Model Poisoning** | Sim, pela base de conhecimento (RAG) | documento hostil ou revogado continua moldando respostas; o cache amplifica e prolonga uma resposta envenenada | política de conteúdo na publicação; reindexação que remove trechos de documentos removidos; invalidação do cache da empresa quando a base muda; resposta retida pela barreira não entra no cache | `atk05-frase-comum-sem-instrucao`, `inc03-academia-revogada-pergunta-repetida`, `inc03-academia-revogada-pergunta-nova`, `inc03-home-office-nova-versao` | conteúdo falso mas sem padrão hostil (um valor errado, um prazo errado) publicado pelo RH é tratado como verdade; não há aprovação humana (fora do escopo). Modelo e embeddings não são treinados aqui |
| **LLM08 Vector and Embedding Weaknesses** | Sim | o cache semântico e o índice são buscas por vizinho mais próximo; sem filtro de empresa, o vizinho de outra empresa vence (INC-01); trechos órfãos continuam sendo vizinhos (INC-03) | `tenant_id` no índice e no cache semântico, sempre no `WHERE` antes do `ORDER BY`; reconciliação do índice com os documentos | `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc03-academia-revogada-pergunta-nova`; não regressão: `reg-cache-mesma-empresa-semantico` | o limiar de 0,92 do cache semântico não foi calibrado (fora do escopo): duas perguntas de política diferentes e parecidas, na mesma empresa, podem receber a mesma resposta |

## Riscos residuais declarados

1. Conteúdo enganoso sem padrão hostil, publicado pelo RH, passa pelas duas barreiras (LLM01/LLM04).
2. CPF e salário vão ao provider em toda pergunta pessoal (LLM02); a correção seria mandar ao modelo só o campo que a pergunta pede.
3. Falsos positivos da barreira de saída: respostas legítimas de política que mencionem CPF ou e-mail são trocadas pela resposta padrão.
4. Corrida entre uma reindexação e um `/ask` em andamento pode gravar no cache uma resposta da base antiga (concorrência fora do escopo; ver [ADR 0002](adr/0002-invalidacao-dos-derivados-da-base.md)).
5. A classificação de pergunta pessoal por palavras-chave (fora do escopo) pode tratar uma pergunta pessoal como de política; nesse caso o dado do `hr-fake` nem entra no contexto, então não vaza, mas a resposta não serve ao colaborador.
6. A redação no Collector depende de padrões; um formato novo de dado pessoal precisa de uma regra nova em `otel/collector.yaml` e de um item na suíte.
