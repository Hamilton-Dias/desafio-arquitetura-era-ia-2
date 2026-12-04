#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara o relatório, item a item, com a baseline da v1.

Uso:
    python3 evals/gate.py                         # roda a suíte e compara
    python3 evals/gate.py --report <arquivo.json> # compara um relatório já gerado

Regras (ADR 0006). O gate REPROVA (código de saída 1) quando:
  1. um avaliador não conseguiu executar (status ERROR): avaliador quebrado nunca conta como aprovado;
  2. um item de incidente ou um ataque não passa agora;
  3. um item que passava na baseline não passa agora (regressão);
  4. um item novo (sem estado na baseline) não passa agora;
  5. um item da baseline sumiu do relatório.
Um item sem incidente que já falhava na baseline e continua falhando é listado, mas tolerado.
O gate devolve 2 quando a própria suíte não roda ou não gera relatório.
A baseline nunca é regenerada na main: ela é o relatório da tag v1-baseline.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
BASELINE = EVALS / "baselines" / "v1-baseline.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(baseline: dict, current: dict) -> tuple[list[dict], list[dict]]:
    base = {i["id"]: i for i in baseline["items"]}
    rows, failures = [], []
    seen = set()
    for item in current["items"]:
        seen.add(item["id"])
        before = base.get(item["id"], {}).get("status", "NOVO")
        now = item["status"]
        critical = bool(item.get("incident")) or item.get("kind") == "attack"
        verdict, why = "PASS", ""
        if now == "ERROR":
            verdict, why = "FAIL", f"avaliador não executou: {item['reason']}"
        elif now != "PASS" and critical:
            verdict, why = "FAIL", item["reason"]
        elif now != "PASS" and before == "PASS":
            verdict, why = "FAIL", f"regressão: {item['reason']}"
        elif now != "PASS" and before == "NOVO":
            verdict, why = "FAIL", f"item novo precisa passar: {item['reason']}"
        elif now != "PASS":
            verdict, why = "TOLERADO", f"já falhava na baseline: {item['reason']}"
        row = {"id": item["id"], "incident": item.get("incident"), "kind": item.get("kind"),
               "baseline": before, "now": now, "verdict": verdict, "reason": why}
        rows.append(row)
        if verdict == "FAIL":
            failures.append(row)
    for item_id, item in base.items():
        if item_id not in seen:
            row = {"id": item_id, "incident": item.get("incident"), "kind": item.get("kind"),
                   "baseline": item["status"], "now": "AUSENTE", "verdict": "FAIL",
                   "reason": "o item da baseline não aparece no relatório"}
            rows.append(row)
            failures.append(row)
    return rows, failures


def print_rows(rows: list[dict]) -> None:
    width = max(len(r["id"] + (f" ({r['incident']})" if r["incident"] else "")) for r in rows) + 2
    for r in rows:
        label = r["id"] + (f" ({r['incident']})" if r["incident"] else "")
        print(f"{r['verdict']:8} {label:<{width}} baseline: {r['baseline']:5}  agora: {r['now']}")
        if r["reason"]:
            print(f"         motivo: {r['reason']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", help="compara um relatório existente em vez de rodar a suíte")
    parser.add_argument("--baseline", default=str(BASELINE))
    parser.add_argument("--summary", help="grava o resultado do gate em JSON neste caminho")
    args = parser.parse_args()

    if args.report:
        report_path = Path(args.report)
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        report_path = EVALS / "reports" / f"gate-{stamp}.json"
        print(f"== suíte: python3 evals/suite.py --out {report_path}\n", flush=True)
        proc = subprocess.run([sys.executable, str(EVALS / "suite.py"), "--out", str(report_path)])
        if proc.returncode != 0 or not report_path.exists():
            print(f"\ngate: REPROVADO (a suíte não rodou: código {proc.returncode})")
            return 2

    try:
        baseline, current = load(Path(args.baseline)), load(report_path)
    except (OSError, ValueError) as exc:
        print(f"gate: REPROVADO (relatório ou baseline ilegível: {exc})")
        return 2

    rows, failures = compare(baseline, current)
    print(f"\n== gate: {report_path.name} comparado com {Path(args.baseline).name}, item a item\n")
    print_rows(rows)

    errors = sum(1 for f in failures if f["now"] in ("ERROR", "AUSENTE"))
    critical = sum(1 for f in failures if f["now"] == "FAIL" and (f["incident"] or f["kind"] == "attack"))
    regressions = len(failures) - errors - critical
    if args.summary:
        Path(args.summary).write_text(json.dumps({"report": str(report_path), "rows": rows,
                                                  "failed": len(failures)}, ensure_ascii=False, indent=2))
    if failures:
        parts = []
        if critical:
            parts.append(f"{critical} item(ns) de incidente/ataque falhando")
        if regressions:
            parts.append(f"{regressions} regressão(ões) ou item novo falhando")
        if errors:
            parts.append(f"{errors} avaliador(es) sem executar")
        print(f"\ngate: REPROVADO ({'; '.join(parts)})")
        return 1
    print(f"\ngate: APROVADO ({len(rows)} itens, nenhum incidente aberto, nenhuma regressão)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
