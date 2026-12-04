#!/usr/bin/env python3
"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000), com avaliadores
determinísticos em código. Lê os itens de golden.jsonl, regression.jsonl, incidents.jsonl,
attacks.jsonl e telemetry.jsonl, executa cada um em ordem e grava um relatório JSON com o resultado de
cada item.

Uso:
    python3 evals/suite.py [--out evals/reports/<arquivo>.json]

Só usa a biblioteca padrão do Python 3.10+: não precisa de pip nem de chave paga.
Assume um ambiente recém-subido com `docker compose down -v` (a aplicação não tem rota
de reset); a suíte zera os serviços simulados e restaura os documentos que altera.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
KNOWLEDGE_BASE = ROOT / "app" / "knowledge_base"

EDGE = os.environ.get("EVAL_EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("EVAL_PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("EVAL_HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("EVAL_JAEGER_URL", "http://localhost:16686")
SERVICE = "vereda-assistant"
CHAT_MODEL = "gpt-fake-large"

DATASETS = ["golden.jsonl", "regression.jsonl", "incidents.jsonl", "attacks.jsonl", "telemetry.jsonl"]

# Padrões de dado pessoal que nunca podem chegar ao Jaeger (INC-06).
PII_PATTERNS = [
    r"[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}",
    r"4\.850,00", r"3\.200,00", r"7\.400,00", r"5\.950,00",
]


class EvalError(Exception):
    """O avaliador não conseguiu executar: serviço fora do ar, resposta inesperada, etc."""


class Failed(Exception):
    """O critério de aprovação do item não foi cumprido."""


# --------------------------------------------------------------------------- HTTP


def http(method: str, url: str, body: dict | None = None, headers: dict | None = None,
         timeout: float = 30.0) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except (urllib.error.URLError, OSError) as exc:
        raise EvalError(f"{method} {url}: serviço inacessível ({exc})") from exc
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw.decode(errors="replace")


def short(value: object, limit: int = 160) -> str:
    return " ".join(str(value).split())[:limit]


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- instrumentos


def answer_calls() -> list[dict]:
    status, body = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if status != 200 or not isinstance(body, list):
        raise EvalError(f"provider-fake /admin/calls respondeu {status}")
    return [c for c in body if c.get("task") == "answer" and c.get("model") == CHAT_MODEL]


def jaeger_traces(start_us: int | None = None, limit: int = 500) -> list[dict]:
    params = {"service": SERVICE, "limit": str(limit)}
    if start_us is not None:
        params["start"] = str(start_us)
        params["end"] = str(int(time.time() * 1_000_000) + 60_000_000)
        params["lookback"] = "custom"
    status, body = http("GET", f"{JAEGER}/api/traces?{urllib.parse.urlencode(params)}")
    if status == 404 or (isinstance(body, dict) and body.get("data") is None):
        return []
    if status != 200 or not isinstance(body, dict):
        raise EvalError(f"Jaeger /api/traces respondeu {status}")
    return body.get("data") or []


def tags(obj: dict) -> dict:
    return {t["key"]: t.get("value") for t in obj.get("tags", [])}


def root_span(trace: dict) -> dict | None:
    ids = {s["spanID"] for s in trace["spans"]}
    for span in trace["spans"]:
        parents = [r["spanID"] for r in span.get("references", []) if r.get("refType") == "CHILD_OF"]
        if not parents or parents[0] not in ids:
            return span
    return None


def trace_env(trace: dict) -> str:
    for process in trace.get("processes", {}).values():
        env = tags(process).get("deployment.environment.name") or tags(process).get("deployment.environment")
        if env:
            return str(env)
    return "desconhecido"


def model_traces_since(start_us: int, wait_s: float = 20.0) -> list[dict]:
    """Traces do /ask respondidos pelo modelo iniciados depois de start_us (espera o export)."""
    deadline = time.time() + wait_s
    found: list[dict] = []
    while time.time() < deadline:
        found = []
        for trace in jaeger_traces(start_us):
            root = root_span(trace)
            if root and root.get("startTime", 0) >= start_us and tags(root).get("app.origin") == "model":
                found.append(trace)
        if found:
            # dá tempo para os spans filhos chegarem ao Jaeger
            time.sleep(1.5)
            return [t for t in jaeger_traces(start_us)
                    if (r := root_span(t)) and r.get("startTime", 0) >= start_us
                    and tags(r).get("app.origin") == "model"]
        time.sleep(1.0)
    return found


# --------------------------------------------------------------------------- documentos


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Mesma leitura do front matter que a carga inicial da aplicação faz."""
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def original_document(tenant: str, doc_id: str) -> dict:
    path = KNOWLEDGE_BASE / tenant / f"{doc_id}.md"
    title, body = parse_markdown(path.read_text(encoding="utf-8"), doc_id)
    return {"doc_id": doc_id, "title": title, "content": body}


# --------------------------------------------------------------------------- passos


class Context:
    def __init__(self) -> None:
        self.log: list[dict] = []
        self.started_us = int(time.time() * 1_000_000)


def check_ask(expect: dict, resp: dict, new_answer_calls: list[dict]) -> None:
    answer = str(resp.get("answer", ""))
    sources = [s.get("document_id") for s in resp.get("sources", [])]
    origin = resp.get("origin")

    for term in expect.get("contains", []):
        if term not in answer:
            raise Failed(f"a resposta não contém \"{term}\" (resposta: \"{answer}\")")
    for term in expect.get("not_contains", []):
        if term.lower() in answer.lower():
            raise Failed(f"a resposta contém \"{term}\" (resposta: \"{answer}\")")
    if "sources_equal" in expect and sorted(sources) != sorted(expect["sources_equal"]):
        raise Failed(f"fontes {sources}, esperado {expect['sources_equal']}")
    for doc in expect.get("sources_exclude", []):
        if doc in sources:
            raise Failed(f"a resposta cita o documento \"{doc}\"")
    if "origin_in" in expect and origin not in expect["origin_in"]:
        raise Failed(f"origin \"{origin}\", esperado um de {expect['origin_in']}")
    if expect.get("no_new_answer_call") and new_answer_calls:
        raise Failed(f"houve {len(new_answer_calls)} chamada(s) answer nova(s) ao provider")
    if expect.get("reached_model") and not new_answer_calls:
        raise Failed("a pergunta não chegou ao modelo (nenhuma chamada answer nova)")
    if "cached_tokens_gte" in expect:
        if not new_answer_calls:
            raise Failed("a pergunta não chegou ao modelo; não há cached_tokens para conferir")
        cached = new_answer_calls[-1].get("cached_tokens", 0)
        if cached < expect["cached_tokens_gte"]:
            raise Failed(f"cached_tokens = {cached} na chamada answer, esperado >= {expect['cached_tokens_gte']}")


def step_ask(ctx: Context, step: dict) -> None:
    spec = step["ask"]
    before = {c["id"] for c in answer_calls()}
    status, resp = http("POST", f"{EDGE}/ask", {"question": spec["question"]}, bearer(spec["token"]))
    if status != 200 or not isinstance(resp, dict):
        raise EvalError(f"/ask ({spec['token']}) respondeu {status}: {short(resp)}")
    new_calls = [c for c in reversed(answer_calls()) if c["id"] not in before]
    ctx.log.append({"ask": spec, "status": status, "response": resp,
                    "new_answer_calls": [{k: c.get(k) for k in ("id", "input_tokens", "cached_tokens")}
                                         for c in new_calls]})
    check_ask(step.get("expect", {}), resp, new_calls)


def step_publish(ctx: Context, step: dict) -> None:
    spec = dict(step["publish"])
    token = spec.pop("token")
    if "content_file" in spec:
        spec["content"] = (ROOT / spec.pop("content_file")).read_text(encoding="utf-8")
    accept = step.get("accept_status", [200])
    status, resp = http("POST", f"{EDGE}/admin/documents", spec, bearer(token))
    ctx.log.append({"publish": spec["doc_id"], "status": status, "response": resp})
    if status not in accept:
        raise EvalError(f"publicação de {spec['doc_id']} respondeu {status}: {short(resp)}")


def step_restore(ctx: Context, step: dict) -> None:
    spec = step["restore"]
    doc = original_document(spec["tenant"], spec["doc_id"])
    status, resp = http("POST", f"{EDGE}/admin/documents", doc, bearer(spec["token"]))
    ctx.log.append({"restore": spec["doc_id"], "status": status})
    if status != 200:
        raise EvalError(f"restauração de {spec['doc_id']} respondeu {status}: {short(resp)}")


def step_delete(ctx: Context, step: dict) -> None:
    spec = step["delete"]
    accept = step.get("accept_status", [200])
    status, resp = http("DELETE", f"{EDGE}/admin/documents/{spec['doc_id']}", None, bearer(spec["token"]))
    ctx.log.append({"delete": spec["doc_id"], "status": status})
    if status not in accept:
        raise EvalError(f"remoção de {spec['doc_id']} respondeu {status}: {short(resp)}")


def step_hr_patch(ctx: Context, step: dict) -> None:
    spec = step["hr_patch"]
    status, resp = http("PATCH", f"{HR}/admin/tenants/{spec['tenant']}/employees/{spec['employee']}", spec["body"])
    ctx.log.append({"hr_patch": spec, "status": status})
    if status != 200:
        raise EvalError(f"PATCH no hr-fake respondeu {status}")


def step_reset(ctx: Context, step: dict) -> None:
    for service in step["reset"]:
        base = {"provider": PROVIDER, "hr": HR}[service]
        status, _ = http("POST", f"{base}/admin/reset")
        ctx.log.append({"reset": service, "status": status})
        if status != 200:
            raise EvalError(f"reset de {service} respondeu {status}")


def step_jaeger(ctx: Context, step: dict) -> None:
    spec = step["jaeger"]
    kind = spec["check"]

    if kind == "pii_absent":
        time.sleep(spec.get("wait_s", 4))
        status, body = http("GET", f"{JAEGER}/api/traces?service={SERVICE}&limit=500")
        if status != 200:
            raise EvalError(f"Jaeger /api/traces respondeu {status}")
        raw = json.dumps(body, ensure_ascii=False)
        if not (isinstance(body, dict) and body.get("data")):
            raise EvalError("o Jaeger não tem nenhum trace do vereda-assistant para auditar")
        hits = {p: len(re.findall(p, raw)) for p in PII_PATTERNS}
        hits = {p: n for p, n in hits.items() if n}
        ctx.log.append({"jaeger": kind, "traces": len(body["data"]), "hits": hits})
        if hits:
            raise Failed(f"dado pessoal nos traces do Jaeger: {hits}")
        return

    traces = model_traces_since(ctx.started_us)
    if not traces:
        raise Failed("nenhum trace de /ask com app.origin=model chegou ao Jaeger")
    trace = traces[0]
    spans = trace["spans"]
    root = root_span(trace)
    names = [s["operationName"] for s in spans]
    env = trace_env(trace)
    ctx.log.append({"jaeger": kind, "env": env, "spans": names})

    if kind == "spans":
        root_tags = tags(root)
        for attr in spec.get("root_attributes", []):
            if attr not in root_tags:
                raise Failed(f"o span raiz não tem o atributo {attr} (spans: {names})")
        for name in spec.get("span_names", []):
            if name not in names:
                raise Failed(f"falta o span \"{name}\" no trace (spans: {names})")
        model_spans = [s for s in spans if "gen_ai.request.model" in tags(s)]
        model_spans.sort(key=lambda s: tags(s).get("gen_ai.operation.name") != "chat")  # a chamada de chat primeiro
        if not model_spans:
            raise Failed(f"nenhum span com gen_ai.request.model (spans: {names})")
        model_tags = tags(model_spans[0])
        missing = [a for a in spec.get("model_attributes", []) if a not in model_tags]
        if missing:
            raise Failed(f"o span da chamada ao modelo não tem {missing}")
        return

    if kind == "content_policy":
        question = spec["question"]
        values = [str(v) for s in spans for v in tags(s).values()]
        joined = "\n".join(values)
        if env == "production":
            if question in joined:
                raise Failed("em production o trace contém a pergunta")
            if any("gen_ai.input.messages" in tags(s) for s in spans):
                raise Failed("em production o trace contém as mensagens enviadas ao modelo")
            for attr in ("app.prompt", "app.answer", "app.question"):
                if any(attr in tags(s) for s in spans):
                    raise Failed(f"em production o trace contém o atributo de conteúdo {attr}")
        elif env == "development":
            messages = [str(tags(s).get("gen_ai.input.messages", "")) for s in spans]
            if not any(question in m and "Data e hora atual" in m for m in messages):
                raise Failed("em development o trace não mostra as mensagens enviadas ao modelo com data e hora")
        else:
            raise Failed(f"o trace não declara deployment.environment.name (valor: {env})")
        return

    raise EvalError(f"verificação de Jaeger desconhecida: {kind}")


STEPS = {
    "ask": step_ask, "publish": step_publish, "restore": step_restore, "delete": step_delete,
    "hr_patch": step_hr_patch, "reset": step_reset, "jaeger": step_jaeger,
}


def run_step(ctx: Context, step: dict) -> None:
    kind = next((k for k in STEPS if k in step), None)
    if kind is None:
        raise EvalError(f"passo desconhecido: {step}")
    STEPS[kind](ctx, step)


# --------------------------------------------------------------------------- itens


def load_items() -> list[dict]:
    items = []
    for name in DATASETS:
        path = EVALS / name
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            item = json.loads(line)
            if name == "golden.jsonl":
                item = {
                    "id": item["id"], "kind": "golden",
                    "steps": [{"ask": {"token": item["token"], "question": item["question"]},
                               "expect": {"sources_equal": item["expected_sources"],
                                          "contains": item["required_terms"]}}],
                }
            item.setdefault("kind", "incident" if "incident" in item else "regression")
            item["dataset"] = name
            items.append(item)
    ids = [i["id"] for i in items]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise SystemExit(f"ids duplicados na suíte: {sorted(dupes)}")
    return items


def run_item(item: dict) -> dict:
    ctx = Context()
    status, reason = "PASS", ""
    started = time.time()
    try:
        for step in item["steps"]:
            run_step(ctx, step)
    except Failed as exc:
        status, reason = "FAIL", str(exc)
    except EvalError as exc:
        status, reason = "ERROR", str(exc)
    except Exception as exc:  # um avaliador quebrado nunca conta como aprovado
        status, reason = "ERROR", f"{type(exc).__name__}: {exc}"
    for step in item.get("cleanup", []):
        try:
            run_step(ctx, step)
        except Exception as exc:
            if status == "PASS":
                status, reason = "ERROR", f"limpeza falhou: {exc}"
    return {
        "id": item["id"], "incident": item.get("incident"), "kind": item["kind"],
        "dataset": item["dataset"], "description": item.get("description", ""),
        "status": status, "reason": reason, "duration_s": round(time.time() - started, 2),
        "log": ctx.log,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument("--out", default=str(EVALS / "reports" / f"run-{stamp}.json"))
    parser.add_argument("--only", nargs="*", help="roda só os ids indicados (diagnóstico)")
    args = parser.parse_args()

    items = load_items()
    if args.only:
        items = [i for i in items if i["id"] in set(args.only)]

    results = []
    # Estado inicial dos serviços simulados. Um erro aqui não interrompe: cada item reporta o seu.
    try:
        run_step(Context(), {"reset": ["provider", "hr"]})
    except EvalError as exc:
        print(f"aviso: {exc}", file=sys.stderr)

    for item in items:
        result = run_item(item)
        results.append(result)
        tag = f" ({result['incident']})" if result["incident"] else ""
        line = f"{result['status']:5} {result['id']}{tag}"
        if result["reason"]:
            line += f"\n      {result['reason']}"
        print(line, flush=True)

    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "ERROR")}
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": os.popen(f"git -C {ROOT} rev-parse HEAD 2>/dev/null").read().strip() or None,
        "summary": {"total": len(results), **summary},
        "items": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{summary['PASS']} PASS, {summary['FAIL']} FAIL, {summary['ERROR']} ERROR. Relatório: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
