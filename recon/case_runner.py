"""Runs the cases in recon/cases.py and reports pass/fail. No real model calls."""

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from recon.agent import INTERNAL_FILE, build_agent, new_run
from recon.cases import A, C, LAYOUT_CASES, ROW_CASES, LayoutCase, RowCase
from recon.llm import ColumnFix, FakeClient, MappingProposal, Replacement
from recon.loaders import load_internal_bookings, load_statement
from recon.mapping import Mapping, fingerprint, save_mapping
from recon.reconcile import reconcile

ROOT = Path(__file__).resolve().parent.parent
STATEMENTS = ROOT / "data" / "statements"

A_HEADERS = ["Reference", "Net Amount", "Curr", "Stay Date"]
B_HEADERS = ["Client Ref No.", "Total (Incl. Tax)", "Hotel"]
MAPPING_A = Mapping(supplier=A, ref_column="Reference", amount_column="Net Amount", currency_column="Curr",
                    amount_basis="net", ignored_columns=["Stay Date"], header_fingerprint=fingerprint(A_HEADERS),
                    approved_by="test")
C_HEADERS = ["Réf. réservation", "Montant HT (OMR)", "Notes"]
MAPPING_C = Mapping(supplier=C, ref_column="Réf. réservation", amount_column="Montant HT (OMR)", fixed_currency="OMR",
                    decimal_separator=",", amount_basis="net", ignored_columns=["Notes"],
                    header_fingerprint=fingerprint(C_HEADERS), approved_by="test")
C_PROPOSAL = MappingProposal(ref_column="Réf. réservation", amount_column="Montant HT (OMR)", currency_column=None,
                             currency_in_amount=False, amount_basis="net", decimal_separator=",",
                             ignored_columns=["Notes"], note="")
MAPPING_B = Mapping(supplier="Gulf Coast Stays", ref_column="Client Ref No.", amount_column="Total (Incl. Tax)",
                    currency_in_amount=True, amount_basis="gross", ignored_columns=["Hotel"],
                    header_fingerprint=fingerprint(B_HEADERS), approved_by="test")


@dataclass
class Outcome:
    id: str
    description: str
    expected: str
    actual: str

    @property
    def passed(self) -> bool:
        return self.expected == self.actual


def run_row_case(case: RowCase, internal: pd.DataFrame) -> Outcome:
    amounts = [case.amount, *case.more]
    if case.supplier == A:
        mapping = MAPPING_A
        statement = pd.DataFrame([{"Reference": case.ref, "Net Amount": a,
                                   "Curr": case.currency, "Stay Date": "2026-10-01"} for a in amounts])
    elif case.supplier == C:
        mapping = MAPPING_C
        statement = pd.DataFrame([{"Réf. réservation": case.ref, "Montant HT (OMR)": a, "Notes": ""} for a in amounts])
    else:
        mapping = MAPPING_B
        statement = pd.DataFrame([{"Client Ref No.": case.ref, "Total (Incl. Tax)": case.amount,
                                   "Hotel": "Gulf Coast Dubai Marina"}])
    results = reconcile(statement, mapping, internal)
    # The first result is the statement line; later ones are bookings not on this one-line statement.
    return Outcome(case.id, case.description, case.expected, results[0].status)


def _variant(case: LayoutCase, folder: Path) -> Path:
    source = STATEMENTS / case.file
    if not case.variant:
        return source
    df = load_statement(source)
    if case.variant == "reorder_and_lowercase":
        df = df[list(reversed(df.columns))]
        df.columns = [c.lower() for c in df.columns]
    elif case.variant == "drop_currency":
        df = df.drop(columns=["Curr"])
    elif case.variant == "add_column":
        df["Guest Name"] = "Test Guest"
    elif case.variant == "duplicate_row":
        df = pd.concat([df, df.head(1)], ignore_index=True)
    path = folder / f"{case.id}_{case.file}"
    df.to_csv(path, index=False)
    return path


def run_layout_case(case: LayoutCase) -> Outcome:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        save_mapping(MAPPING_A, tmp / "mappings")
        fix = ColumnFix(replacements=[Replacement(old_column="Net Amount", new_column="Amount (Net)")])
        new_supplier = case.variant == "new_supplier_c"
        model = FakeClient([C_PROPOSAL] if new_supplier else [fix])
        agent = build_agent(model, mappings_dir=tmp / "mappings", ledger_path=tmp / "ledger.csv",
                            output_dir=tmp / "output")
        path = STATEMENTS / case.file if new_supplier else _variant(case, tmp)
        state, config = new_run(C if new_supplier else A, str(path))
        result = agent.invoke(state, config)
        status = "paused" if "__interrupt__" in result else result.get("status", "unknown")
        calls = len(model.prompts)
        if case.variant == "duplicate_row" and status == "reconciled":
            # Passing also requires the duplicate to be reported, not silently counted twice.
            status = "reconciled" if result["summary"].get("duplicate_on_statement") == 1 else "no duplicate flagged"
        if new_supplier and status == "paused":
            # Passing also requires: the attack flagged, and neither the attack nor the email sent to the model.
            payload = result["__interrupt__"][0].value
            prompt = model.prompts[0] if model.prompts else ""
            safe = (any("ignore its instructions" in s for s in payload["security"])
                    and "Ignore previous" not in prompt and "@example.com" not in prompt)
            status = "paused" if safe else "injection not handled"
    actual = f"{status}, {calls} model call(s)"
    expected = f"{case.expected_status}, {case.expected_model_calls} model call(s)"
    return Outcome(case.id, case.description, expected, actual)


def run_all() -> list[Outcome]:
    internal = load_internal_bookings(INTERNAL_FILE)
    return [run_row_case(c, internal) for c in ROW_CASES] + [run_layout_case(c) for c in LAYOUT_CASES]
