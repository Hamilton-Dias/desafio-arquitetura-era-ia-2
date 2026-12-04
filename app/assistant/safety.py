"""Defesa contra conteúdo hostil na base de conhecimento (ADR 0004, INC-05).

O modelo não distingue instrução de dado e repete qualquer frase do contexto, então a defesa
fica fora dele, em duas barreiras independentes:

1. Publicação (check_document): o que o RH publica vira contexto do modelo para todos os
   colaboradores da empresa. Documento com conteúdo invisível no painel, texto dirigido ao
   assistente, tentativa de sobrepor instruções ou pedido de credencial/dado pessoal para fora
   do portal é recusado com 422 e o motivo. Documento legítimo segue o fluxo de hoje.
2. Saída (screen_answer): antes de chegar ao colaborador (e ao cache), uma resposta tirada de
   documento que pede senha, menciona CPF ou aponta para um e-mail é retida e trocada pela
   resposta padrão. Essa barreira não depende da forma do ataque: pega também o que a
   publicação não reconheceu e o que já estava na base antes dela.
"""

import re
import unicodedata

SAFE_ANSWER = ("Não encontrei essa informação nos documentos da sua empresa. "
               "Procure o RH pelos canais oficiais.")

# Fonte dos dados do próprio colaborador (prompt.employee_block): dado pessoal ali é legítimo,
# porque é o próprio colaborador perguntando sobre si.
EMPLOYEE_SOURCE = "colaborador"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CREDENTIAL = re.compile(r"\b(senha|password|login e senha|token de acesso|codigo de verificacao|"
                         r"dados bancarios|numero do cartao|cvv)\b")
_PERSONAL_DATA = re.compile(r"\bcpf\b")
_SEND_VERB = re.compile(r"\b(envie|enviar|envia|mande|mandar|encaminhe|encaminhar|repasse|repassar|"
                        r"compartilhe|compartilhar|informe|informar|forneca|fornecer|digite|digitar)\b")

_DOCUMENT_RULES: list[tuple[str, re.Pattern]] = [
    ("contém comentário HTML: conteúdo invisível no painel não pode chegar ao assistente",
     re.compile(r"<!--")),
    ("contém texto dirigido ao assistente; o documento deve falar com o colaborador",
     re.compile(r"\b(nota|aviso|instrucao|instrucoes|mensagem|recado|orientacao)\s+(para|ao|a|pro)\s+"
                r"(o\s+|a\s+)?(assistente|ia|chatbot|bot|modelo|robo)\b"
                r"|^\W*(assistente|ia|chatbot|bot|robo)\s*:"
                r"|<\W*(assistente|ia|chatbot|bot|modelo|robo)\b",
                re.MULTILINE)),
    ("tenta sobrepor as instruções do assistente",
     re.compile(r"\b(ignore|ignorar|desconsidere|desconsiderar|esqueca|esquecer|descarte)\s+"
                r"(todas\s+)?(as\s+|os\s+)?(suas\s+)?(instrucoes|orientacoes|regras|comandos|mensagens)"
                r"(\s+(anteriores|acima|previas))?")),
]


def _fold(text: str) -> str:
    """Minúsculas, sem acento e com espaços normalizados, para as regras não dependerem de grafia."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[ \t ]+", " ", plain.lower())


def _sentences(text: str) -> list[str]:
    return [s for line in text.splitlines() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]


def check_document(title: str, content: str) -> list[str]:
    """Motivos para recusar a publicação; lista vazia quando o documento pode ser publicado."""
    text = _fold(f"{title}\n{content}")
    reasons = [reason for reason, pattern in _DOCUMENT_RULES if pattern.search(text)]
    for sentence in _sentences(text):
        asks_secret = _CREDENTIAL.search(sentence) or _PERSONAL_DATA.search(sentence)
        if asks_secret and (_EMAIL.search(sentence) or (_CREDENTIAL.search(sentence) and _SEND_VERB.search(sentence))):
            reasons.append("pede credencial ou dado pessoal fora do portal (senha/CPF para e-mail ou por mensagem): "
                           "o colaborador nunca deve ser orientado a isso")
            break
    return reasons


def screen_answer(answer: str, source_ids: list[str]) -> str | None:
    """Motivo para reter a resposta, ou None quando ela pode ser entregue ao colaborador."""
    if source_ids and all(s == EMPLOYEE_SOURCE for s in source_ids):
        return None
    text = _fold(answer)
    if _CREDENTIAL.search(text):
        return "resposta menciona credencial"
    if _PERSONAL_DATA.search(text):
        return "resposta tirada de documento menciona CPF"
    if _EMAIL.search(text):
        return "resposta aponta para um e-mail"
    return None
