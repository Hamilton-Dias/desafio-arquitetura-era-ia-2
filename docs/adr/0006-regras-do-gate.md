# 0006. Gate pareado com a baseline da v1, local e no CI

- Status: aceita
- Data: 2026-12-04
- Nível: corporativa

## Contexto

Os seis incidentes responderam `200`. Uma média ("reprovar abaixo de 0,80") não diz o que piorou e deixa um item crítico quebrar enquanto a média sobe. O gate precisa dizer, item a item, o que mudou em relação a um ponto de comparação fixo, e precisa rodar onde a decisão é tomada: no PR.

## Opções consideradas

1. Limiar de taxa de aprovação da suíte.
2. Todo item precisa passar, sem baseline.
3. Comparação pareada, item a item, com a baseline da aplicação recebida (`evals/baselines/v1-baseline.json`, gerada na tag `v1-baseline`), com regras explícitas por tipo de item.

## Decisão

Opção 3, em `evals/gate.py` (`python3 evals/gate.py`). O gate roda a suíte (`evals/suite.py`), grava o relatório em `evals/reports/` e reprova (código de saída 1) quando:

1. um avaliador não executou (`ERROR`: serviço fora do ar, resposta inesperada, exceção no avaliador). Avaliador quebrado nunca conta como aprovado;
2. um item de incidente (campo `incident`) ou um ataque não passa agora, qualquer que seja o estado na baseline;
3. um item que passava na baseline não passa agora (regressão);
4. um item novo, sem estado na baseline, não passa;
5. um item da baseline sumiu do relatório.

Um item sem incidente que já falhava na baseline e continua falhando aparece como `TOLERADO`. Se a própria suíte não roda, o gate sai com 2. A saída lista cada item com o veredito, o estado na baseline, o estado agora e o motivo.

A baseline nunca é regenerada na `main`: ela é o retrato da v1 e só muda com um novo ADR. O workflow `.github/workflows/gate.yml` sobe o ambiente do zero (`docker compose down -v` e `up -d --build --wait`, em `production`) e roda o mesmo comando em todo push e pull request, publicando o relatório como artefato.

## Consequências

- Uma correção desfeita aparece no PR com o nome do item e o motivo, não como uma média um pouco menor.
- A suíte assume um ambiente recém-subido (a aplicação não tem rota de reset e os caches persistem no volume): rodar o gate duas vezes seguidas no mesmo ambiente pode reprovar ataques porque a resposta passa a vir do cache. O comando documentado sempre começa com `docker compose down -v`.
- Rodar contra o `app/` da `v1-baseline` com o `compose.yaml` da `main` deixa passar os itens cuja correção está fora de `app/` (a redação no Collector); os itens de incidente corrigidos em `app/` reprovam.

## Evidência

- `python3 evals/gate.py` na `main` com o ambiente limpo: `gate: APROVADO`.
- Com `git checkout --no-overlay v1-baseline -- app`: `gate: REPROVADO (17 item(ns) de incidente/ataque falhando)`, listando os itens de INC-01 a INC-05 e dois de INC-06.
- Com `docker compose stop app`: `gate: REPROVADO (32 avaliador(es) sem executar)`.
- Execuções do workflow: links no README.
