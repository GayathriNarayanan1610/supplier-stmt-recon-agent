"""Print the test set with expected and actual results and the pass rate.

Run:  python scripts/eval_report.py
Writes docs/test_results.md for the submission.
"""

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from recon.case_runner import run_all  # noqa: E402
from recon.cases import LAYOUT_CASES, ROW_CASES  # noqa: E402


def main() -> int:
    outcomes = run_all()
    traps = {c.id: c.trap for c in ROW_CASES}
    passed = sum(o.passed for o in outcomes)

    lines = [
        "# Test set results",
        "",
        f"Run on {date.today().isoformat()} with `python scripts/eval_report.py`. "
        f"**Pass rate: {passed}/{len(outcomes)}.**",
        "",
        f"{len(ROW_CASES)} row cases send one statement line through the real reconciliation code. "
        f"{len(LAYOUT_CASES)} layout cases send a whole file through the agent with a fake model, "
        "so the number of model calls can be checked exactly.",
        "",
        "| Case | What it checks | Trap | Expected | Actual | Result |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for o in outcomes:
        mark = "pass" if o.passed else "FAIL"
        lines.append(f"| {o.id} | {o.description} | {traps.get(o.id, '-')} | {o.expected} | {o.actual} | {mark} |")

    report = "\n".join(lines) + "\n"
    out = ROOT / "docs" / "test_results.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(report, encoding="utf-8")

    for o in outcomes:
        print(f"{'PASS' if o.passed else 'FAIL'}  {o.id}  {o.description:<55} expected: {o.expected:<32} actual: {o.actual}")
    print(f"\nPass rate: {passed}/{len(outcomes)}   (written to {out.relative_to(ROOT)})")
    return 0 if passed == len(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
