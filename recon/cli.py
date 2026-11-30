"""Command line for the reconciliation agent.

  python -m recon.cli run --supplier "Desert Rose Hotels" --file data/statements/supplier_a_2026-10.csv
  python -m recon.cli ledger
  python -m recon.cli reset        # delete saved mappings, results and the ledger before a clean demo
"""

import argparse
import getpass
import os
import re
import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv
from langgraph.types import Command

from recon import ledger
from recon.agent import INTERNAL_FILE, OUTPUT_DIR, build_agent, new_run
from recon.loaders import load_internal_bookings, load_statement
from recon.mapping import MAPPINGS_DIR, Mapping, clean_header
from recon.validate import BLOCK_PREFIX, validate

EDITABLE = ["ref_column", "amount_column", "currency_column", "currency_in_amount",
            "fixed_currency", "decimal_separator", "amount_basis", "ignored_columns"]
TITLES = {"onboard": "NEW SUPPLIER: proposed column mapping",
          "meaning changed": "MEANING CHANGED: same columns, but the amounts no longer fit the saved mapping"}


def _samples(statement, column: str | None) -> str:
    if not column:
        return "-"
    for col in statement.columns:
        if clean_header(col) == clean_header(column):
            return " | ".join(statement[col].head(3).astype(str))
    return "(not in file)"


def show_proposal(payload: dict, statement) -> None:
    p = payload["proposal"]
    title = TITLES.get(payload["reason"], f"LAYOUT CHANGED: column(s) {payload['missing']} are missing")
    print(f"\n=== {title} ===")
    print(f"{'Role':<12} {'Column':<22} Sample values")
    print(f"{'reference':<12} {p['ref_column']:<22} {_samples(statement, p['ref_column'])}")
    print(f"{'amount':<12} {p['amount_column']:<22} {_samples(statement, p['amount_column'])}")
    currency = p["currency_column"] or (f"(fixed: {p['fixed_currency']})" if p.get("fixed_currency")
                                        else "(inside the amount)")
    print(f"{'currency':<12} {currency:<22} {_samples(statement, p['currency_column'])}")
    print(f"amount basis: {p['amount_basis']}   decimal separator: '{p.get('decimal_separator', '.')}'   "
          f"ignored: {', '.join(p['ignored_columns']) or '-'}")
    if payload.get("model_note"):
        label = "why paused:  " if payload["reason"] == "meaning changed" else "model note:  "
        print(f"{label} {payload['model_note']}")
    if payload.get("security"):
        print("SECURITY (this text was removed or redacted before any model call):")
        for s in payload["security"]:
            print(f"  ! {s}")
    if payload["warnings"]:
        print("CHECKS FAILED:")
        for w in payload["warnings"]:
            print(f"  ! {w}")
    else:
        print("checks: all passed (columns exist, sample rows readable, amounts agree with our bookings)")


def _parse_edit(text: str) -> tuple[str, object]:
    key, _, value = text.partition("=")
    key, value = key.strip(), value.strip()
    if key not in EDITABLE:
        raise ValueError(f"can only edit: {', '.join(EDITABLE)}")
    if key == "currency_in_amount":
        return key, value.lower() in ("true", "yes", "1")
    if key == "ignored_columns":
        return key, [v.strip() for v in value.split(",") if v.strip()]
    if key in ("currency_column", "fixed_currency") and value.lower() in ("", "none", "null"):
        return key, None
    return key, value


def ask_person(payload: dict, statement, internal) -> dict:
    edits: dict = {}
    while True:
        current = {**payload["proposal"], **edits}
        payload = {**payload, "proposal": current,
                   "warnings": validate(Mapping(**current), statement, internal)}
        show_proposal(payload, statement)
        choice = input("\n[a]pprove, [e]dit, [r]eject: ").strip().lower()
        if choice.startswith("a"):
            if any(w.startswith(BLOCK_PREFIX) for w in payload["warnings"]):
                print("  Approval is blocked. Edit ref_column, or reject.")
                continue
            approver = input(f"Approved by [{getpass.getuser()}]: ").strip() or getpass.getuser()
            return {"action": "approve", "edits": edits, "approver": approver}
        if choice.startswith("r"):
            return {"action": "reject"}
        if choice.startswith("e"):
            text = input("field=value (e.g. amount_basis=gross): ")
            try:
                key, value = _parse_edit(text)
                edits[key] = value
            except ValueError as exc:
                print(f"  {exc}")


FREE_TIER_NOTICE = ("NOTE: GEMINI_PAID_TIER is not 'true'. On Gemini's free tier, prompts may be used to "
                    "improve Google's products. Use demo data only, or set GEMINI_PAID_TIER=true on a paid key.")


def period_arg(text: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        raise argparse.ArgumentTypeError("period must look like 2026-10")
    return text


def cmd_run(args) -> int:
    from recon.llm import GeminiClient

    if os.environ.get("GEMINI_PAID_TIER", "false").lower() != "true":
        print(FREE_TIER_NOTICE)

    statement = load_statement(args.file)
    internal = load_internal_bookings(INTERNAL_FILE)
    agent = build_agent(GeminiClient(model=args.model))
    state, config = new_run(args.supplier, args.file, sample_rows=args.sample_rows, period=args.period)

    result = agent.invoke(state, config)
    while "__interrupt__" in result:
        decision = ask_person(result["__interrupt__"][0].value, statement, internal)
        result = agent.invoke(Command(resume=decision), config)

    print(f"\n=== Run {state['run_id']}: {result.get('status', 'unknown').upper()} ===")
    for w in result.get("warnings", []) if result.get("status") == "reconciled" else []:
        print(f"note: {w}")
    for s in result.get("security", []):
        print(f"security: {s}")
    if result.get("message"):
        print(result["message"])
    if result.get("summary"):
        print("Summary:", result["summary"])
        report = load_statement(result["report"])
        problems = report[report["status"] != "matched"]
        if not problems.empty:
            print(problems[["booking_ref", "status", "statement_amount", "internal_amount",
                            "statement_currency", "internal_currency", "difference"]]
                  .to_string(index=False))
        print(f"Full result: {result['report']}")

    run_rows = [r for r in ledger.read() if r["run_id"] == state["run_id"]]
    tokens = sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in run_rows)
    calls = sum(1 for r in run_rows if r["model"] != "none")
    print(f"Model calls this run: {calls}, tokens: {tokens}")
    return 0 if result.get("status") == "reconciled" else 1


def cmd_ledger(_args) -> int:
    rows = ledger.read()
    if not rows:
        print("Ledger is empty.")
        return 0
    print(ledger.summary_table(rows))
    return 0


def cmd_reset(_args) -> int:
    for folder in (MAPPINGS_DIR, OUTPUT_DIR):
        for item in folder.glob("*"):
            if item.name == ".gitkeep":
                continue
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    print("Removed saved mappings, results and the token ledger.")
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="recon", description="Supplier statement reconciliation agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="reconcile one statement (onboards the supplier the first time)")
    run.add_argument("--supplier", required=True, help="supplier name as in the internal bookings file")
    run.add_argument("--file", required=True, type=Path)
    run.add_argument("--period", type=period_arg, help="statement month as YYYY-MM; only bookings with a check-in in this "
                     "month can be reported as missing on the statement")
    run.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite"))
    run.add_argument("--sample-rows", type=int, default=int(os.environ.get("SAMPLE_ROWS", 3)),
                     help="rows sent to the model when onboarding (default 3)")
    run.set_defaults(func=cmd_run)

    sub.add_parser("ledger", help="print the token ledger").set_defaults(func=cmd_ledger)
    sub.add_parser("reset", help="clear mappings, results and ledger").set_defaults(func=cmd_reset)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
