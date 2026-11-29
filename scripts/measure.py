"""Development measurements: the 'one saving' and the model comparison.

Runs the onboarding call for both suppliers under four settings and records
tokens and whether the proposal was correct. This is development spend, so it
goes to output/measurements.csv, NOT the demo token ledger.

  1. flash-lite, whole file,  default thinking   <- naive baseline ("before")
  2. flash-lite, 3 rows,      default thinking   <- effect of sending less
  3. flash-lite, 3 rows,      minimal thinking   <- chosen setting ("after")
  4. 3.5-flash,  3 rows,      minimal thinking   <- what a stronger model adds

Run:  python scripts/measure.py          (8 model calls, a few thousand tokens)
"""

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from recon.llm import GeminiClient, MappingProposal, mapping_prompt  # noqa: E402
from recon.loaders import load_statement  # noqa: E402
from recon.prices import cost_usd  # noqa: E402

CASES = {
    "Supplier A (CSV)": (ROOT / "data/statements/supplier_a_2026-10.csv",
                         dict(ref_column="Reference", amount_column="Net Amount", currency_column="Curr",
                              currency_in_amount=False, amount_basis="net")),
    "Supplier B (Excel)": (ROOT / "data/statements/supplier_b_2026-10.xlsx",
                           dict(ref_column="Client Ref No.", amount_column="Total (Incl. Tax)",
                                currency_column=None, currency_in_amount=True, amount_basis="gross")),
}

SETTINGS = [
    ("1 baseline", "gemini-3.1-flash-lite", None, "default"),
    ("2 fewer rows", "gemini-3.1-flash-lite", 3, "default"),
    ("3 chosen", "gemini-3.1-flash-lite", 3, "minimal"),
    ("4 stronger model", "gemini-3.5-flash", 3, "minimal"),
]


def is_correct(answer: MappingProposal, expected: dict) -> bool:
    got = answer.model_dump()
    return all((got[k] or None) == (v or None) for k, v in expected.items())


def main() -> None:
    load_dotenv(ROOT / ".env")
    out = ROOT / "output" / "measurements.csv"
    out.parent.mkdir(exist_ok=True)
    rows = []
    for label, model, n_rows, thinking in SETTINGS:
        client = GeminiClient(model=model, thinking=thinking)
        for case, (path, expected) in CASES.items():
            statement = load_statement(path)
            sample = statement if n_rows is None else statement.head(n_rows)
            prompt = mapping_prompt(list(statement.columns), sample.astype(str).values.tolist())
            answer, usage = client.generate(prompt, MappingProposal)
            rows.append({
                "setting": label, "model": model, "rows_sent": len(sample), "thinking": thinking,
                "supplier": case, "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens, "thinking_tokens": usage.thinking_tokens,
                "cost_usd": f"{cost_usd(model, usage.input_tokens, usage.output_tokens):.6f}",
                "correct": is_correct(answer, expected),
            })
            print(rows[-1])

    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved {len(rows)} measurements to {out}")


if __name__ == "__main__":
    main()
