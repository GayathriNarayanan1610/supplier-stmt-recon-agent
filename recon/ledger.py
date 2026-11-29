"""Token ledger: one row for every model call, plus one row for every run that made none.

Columns follow the brief's ledger template (step, model, input tokens,
output tokens, cost in USD, why a model here), with a run id so rows can be
summed per run.
"""

import csv
from datetime import datetime, timezone
from pathlib import Path

from recon.prices import cost_usd

LEDGER_PATH = Path(__file__).resolve().parent.parent / "output" / "token_ledger.csv"
BUDGET_TOKENS = 10_000

FIELDS = ["timestamp", "run_id", "step", "supplier", "file", "model",
          "input_tokens", "output_tokens", "thinking_tokens", "cost_usd", "why", "prompt_version"]


def record(*, run_id: str, step: str, supplier: str, file: str, model: str,
           input_tokens: int = 0, output_tokens: int = 0, thinking_tokens: int = 0,
           why: str, prompt_version: str = "", path: Path = LEDGER_PATH) -> dict:
    """output_tokens already includes thinking_tokens, because both are billed as output."""
    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_id, "step": step, "supplier": supplier, "file": file, "model": model,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "cost_usd": f"{cost_usd(model, input_tokens, output_tokens):.6f}" if model != "none" else "0",
        "why": why, "prompt_version": prompt_version,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open(encoding="utf-8") as f:
            header = f.readline().strip().split(",")
        if header != FIELDS:
            raise RuntimeError(f"{path} was written by an older version (different columns). "
                               "Run `python -m recon.cli reset` or move the file before continuing.")
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow(row)
    return row


def read(path: Path = LEDGER_PATH) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def summary_table(rows: list[dict]) -> str:
    """The brief's ledger template, filled with measured numbers."""
    lines = [f"{'Step':<34} {'Model':<24} {'Input':>7} {'Output':>7} {'Cost USD':>10}  Why"]
    total_in = total_out = 0
    total_cost = 0.0
    for r in rows:
        tin, tout = int(r["input_tokens"]), int(r["output_tokens"])
        total_in, total_out = total_in + tin, total_out + tout
        total_cost += float(r["cost_usd"])
        label = f"{r['step']}: {r['supplier']}"
        lines.append(f"{label:<34.34} {r['model']:<24} {tin:>7} {tout:>7} {float(r['cost_usd']):>10.6f}  {r['why']}")
    total = total_in + total_out
    status = "within" if total <= BUDGET_TOKENS else "OVER"
    lines.append(f"{'Total for the demo':<34} {'':<24} {total_in:>7} {total_out:>7} {total_cost:>10.6f}  "
                 f"{total:,} of {BUDGET_TOKENS:,} tokens ({status} budget)")
    return "\n".join(lines)
