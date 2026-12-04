# Changelog do assistente

## 2026-12-04
- Resposta aos incidentes de setembro (INC-01 a INC-06), com as decisões em `docs/adr/`.
- Cache de respostas com a empresa na chave e no filtro; respostas com dados do colaborador não são cacheadas (ADR 0001).
- Reindexação remove trechos de documentos removidos e apaga as respostas em cache da empresa quando a base muda (ADR 0002).
- Data e hora passam para o fim do system prompt, depois do manual: o prefixo estável volta a ser aproveitado pelo cache do provider (ADR 0003).
- Política de conteúdo na publicação (`422` com o motivo) e barreira na saída contra conteúdo hostil (ADR 0004).
- Spans por etapa com GenAI semantic conventions, captura de conteúdo só em `development` e exportação pelo OpenTelemetry Collector, que redige CPF e salário (ADR 0005).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
