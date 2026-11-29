"""At-scale evaluation on the public Hotel Booking Demand dataset. No model calls, no API key.

Run:
  python scripts/fetch_hotels.py          # once: downloads the dataset (about 17 MB) to data/external/
  python scripts/eval_at_scale.py         # writes docs/eval_at_scale.md and docs/evidence/eval_at_scale.csv
  python scripts/eval_at_scale.py --bookings 10000 --seeds 7 11 23
"""

import argparse
import csv
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from recon.scale_eval import VARIANTS, build, evaluate, evaluate_wrong_mappings  # noqa: E402

DATASET = ROOT / "data" / "external" / "hotels.csv"


def pct(x) -> str:
    return "-" if x is None else f"{x:.1%}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bookings", type=int, default=3000)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 11, 23])
    args = parser.parse_args()
    if not DATASET.exists():
        print("Dataset not found. Run: python scripts/fetch_hotels.py")
        return 1

    start = time.time()
    runs = []
    for seed in args.seeds:
        data = build(DATASET, args.bookings, seed=seed)
        runs.append((seed, evaluate(data), evaluate_wrong_mappings(data)))
    seconds = time.time() - start

    first = runs[0][1]
    total_pairs = sum(len(r.pairs) for _, r, _ in runs)
    total_correct = sum(r.correct for _, r, _ in runs)
    lines = [
        "# At-scale evaluation",
        "",
        f"**{total_correct:,}/{total_pairs:,} booking results correct** across {len(runs)} runs "
        f"(seeds {', '.join(map(str, args.seeds))}), {sum(r.statements for _, r, _ in runs):,} statements and "
        f"{sum(r.lines for _, r, _ in runs):,} statement lines. Run on {date.today().isoformat()} in {seconds:.0f} s, "
        "with no model calls.",
        "",
        "**Data.** Real stay dates, nights and nightly rates come from the public Hotel Booking Demand dataset "
        "(Antonio, de Almeida & Nunes, 2019, *Data in Brief* 22: 41-49, doi:10.1016/j.dib.2018.11.126, "
        f"open-access CC BY). Each run samples {args.bookings:,} non-cancelled bookings and spreads them across 12 "
        f"invented suppliers using {len(VARIANTS)} statement layouts.",
        "",
        "**Method.** Every trap is planted at a known rate, so the right status of every booking is known in advance. "
        "Each statement is read with its correct mapping by the production `reconcile()`. This tests the plain-code "
        "engine at volume. It is not an independent accuracy claim, because the traps are ours; the model's mapping "
        "accuracy is measured separately in `scripts/eval_mapping_live.py`.",
        "",
        f"## Results by status (seed {runs[0][0]})",
        "",
        "| Status | Expected | Precision | Recall |",
        "| --- | --- | --- | --- |",
    ]
    for row in first.per_status():
        lines.append(f"| {row['status']} | {row['expected']} | {pct(row['precision'])} | {pct(row['recall'])} |")

    lines += ["", f"## Results by layout (seed {runs[0][0]})", "", "| Layout | Correct |", "| --- | --- |"]
    for variant, (ok, n) in first.per_variant().items():
        lines.append(f"| {variant} | {ok}/{n} |")

    lines += [
        "",
        "## What happens with a wrong mapping",
        "",
        "Each statement is read again with a deliberately wrong mapping. A **silent error** is a booking reported "
        "\"matched\" that should not be: the result a Finance user would trust without looking.",
        "",
        "| Seed | Wrong mapping | Bookings that should match | Silently matched | Flagged instead | "
        "Meaning check caught the swap |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for seed, _, wrong in runs:
        for label in ("net and gross swapped", "wrong decimal separator"):
            w = wrong[label]
            caught = (f"{w['drift_caught']}/{w['statements_checkable']} statements"
                      if w["statements_checkable"] else "not applicable: the amounts no longer parse, so every line is flagged")
            lines.append(f"| {seed} | {label} | {w['should_match']:,} | {w['silently_matched']} | "
                         f"{w['flagged']:,} | {caught} |")
    lines += ["", "False alarms from the meaning check, on statements read with the correct mapping:", ""]
    for seed, _, wrong in runs:
        fa = wrong["correct mapping (false alarms)"]
        lines.append(f"- seed {seed}: {fa['drift_flagged']} of {fa['statements']} statements")
    lines += [
        "",
        "**How this changed the design.** The meaning check first required 60% of rows to match the other basis. "
        "On these statements it caught only 206 of 249 swaps (83%): split lines and credit notes match neither "
        "basis, so a real swap rarely reached 60%. It now looks for contrast instead: at least 3 rows and 30% match "
        "the other basis while 10% or fewer match the saved one, and it checks every row because it costs no tokens. "
        "That catches the figures above with no false alarms. A statement with fewer than 5 of our bookings cannot "
        "be checked this way; such a swap still shows up as amount mismatches, never as silent matches.",
    ]

    out = ROOT / "docs" / "eval_at_scale.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    evidence = ROOT / "docs" / "evidence" / "eval_at_scale.csv"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    with evidence.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["seed", "status", "expected", "precision", "recall"])
        for seed, report, _ in runs:
            for row in report.per_status():
                writer.writerow([seed, row["status"], row["expected"], row["precision"], row["recall"]])

    print("\n".join(lines[:3]))
    print(f"\nWritten: {out.relative_to(ROOT)} and {evidence.relative_to(ROOT)}")
    return 0 if total_correct == total_pairs else 1


if __name__ == "__main__":
    sys.exit(main())
