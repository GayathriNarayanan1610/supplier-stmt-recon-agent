"""Phase 2 tests: the LangGraph flow with a fake model (no network, no tokens).

Covers onboarding, approval, reuse with zero model calls, the changed-column
stop, rejection, and the ledger.
"""

import csv
import shutil
from pathlib import Path

import pytest
from langgraph.types import Command

from recon import ledger
from recon.agent import build_agent, new_run
from recon.llm import ColumnFix, FakeClient, MappingProposal, Replacement
from recon.mapping import load_mapping

ROOT = Path(__file__).resolve().parent.parent
STATEMENTS = ROOT / "data" / "statements"
A = "Desert Rose Hotels"
B = "Gulf Coast Stays"

A_PROPOSAL = MappingProposal(ref_column="Reference", amount_column="Net Amount", currency_column="Curr",
                             currency_in_amount=False, amount_basis="net", ignored_columns=["Stay Date"],
                             note="Net amounts.")
B_PROPOSAL = MappingProposal(ref_column="Client Ref No.", amount_column="Total (Incl. Tax)",
                             currency_column=None, currency_in_amount=True, amount_basis="gross",
                             ignored_columns=["Hotel"], note="Currency is inside the amount.")
APPROVE = {"action": "approve", "approver": "test"}


@pytest.fixture(scope="module", autouse=True)
def generated_data():
    if not (ROOT / "data" / "internal_bookings.csv").exists():
        import subprocess, sys
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_data.py")], check=True)


@pytest.fixture
def dirs(tmp_path):
    return {"mappings_dir": tmp_path / "mappings", "ledger_path": tmp_path / "ledger.csv",
            "output_dir": tmp_path / "output"}


def run(model, dirs, supplier, file, decisions=()):
    """Run the agent; answer each pause with the next decision. Returns (result, interrupts)."""
    agent = build_agent(model, **dirs)
    state, config = new_run(supplier, str(file))
    result = agent.invoke(state, config)
    pauses = []
    decisions = list(decisions)
    while "__interrupt__" in result:
        pauses.append(result["__interrupt__"][0].value)
        result = agent.invoke(Command(resume=decisions.pop(0)), config)
    return result, pauses


def onboard_a(dirs):
    return run(FakeClient([A_PROPOSAL]), dirs, A, STATEMENTS / "supplier_a_2026-10.csv", [APPROVE])


def test_onboarding_asks_a_person_then_saves_and_reconciles(dirs):
    result, pauses = onboard_a(dirs)
    assert len(pauses) == 1 and pauses[0]["reason"] == "onboard"
    assert pauses[0]["warnings"] == []                     # code checks agree with the model
    assert result["status"] == "reconciled"
    assert result["summary"]["matched"] == 17
    saved = load_mapping(A, dirs["mappings_dir"])
    assert saved.approved_by == "test" and saved.amount_basis == "net"


def test_only_header_and_three_rows_reach_the_model(dirs):
    model = FakeClient([A_PROPOSAL])
    run(model, dirs, A, STATEMENTS / "supplier_a_2026-10.csv", [APPROVE])
    prompt = model.prompts[0]
    assert "BK-1003" in prompt and "BK-1004" not in prompt


def test_repeat_run_makes_zero_model_calls(dirs):
    onboard_a(dirs)
    no_answers = FakeClient([])   # any model call would fail: pop from an empty list
    result, pauses = run(no_answers, dirs, A, STATEMENTS / "supplier_a_2026-10_resend.csv")
    assert pauses == [] and result["status"] == "reconciled"
    assert no_answers.prompts == []
    rows = ledger.read(dirs["ledger_path"])
    assert rows[-1]["model"] == "none" and rows[-1]["input_tokens"] == "0"


def test_changed_column_stops_and_asks_about_that_column_only(dirs):
    onboard_a(dirs)
    fix = ColumnFix(replacements=[Replacement(old_column="Net Amount", new_column="Amount (Net)")])
    model = FakeClient([fix])
    result, pauses = run(model, dirs, A, STATEMENTS / "supplier_a_2026-11_renamed.csv", [APPROVE])
    assert pauses[0]["reason"] == "layout fix" and pauses[0]["missing"] == ["Net Amount"]
    assert "Amount (Net)" in model.prompts[0] and "Curr" not in model.prompts[0]
    assert result["status"] == "reconciled"
    assert load_mapping(A, dirs["mappings_dir"]).amount_column == "Amount (Net)"


def test_rejecting_the_fix_reconciles_nothing(dirs):
    onboard_a(dirs)
    fix = ColumnFix(replacements=[Replacement(old_column="Net Amount", new_column="Amount (Net)")])
    result, _ = run(FakeClient([fix]), dirs, A, STATEMENTS / "supplier_a_2026-11_renamed.csv",
                    [{"action": "reject"}])
    assert result["status"] == "rejected" and "summary" not in result
    assert load_mapping(A, dirs["mappings_dir"]).amount_column == "Net Amount"


def test_missing_column_with_nothing_to_replace_it_stops_without_a_model_call(dirs, tmp_path):
    onboard_a(dirs)
    src = STATEMENTS / "supplier_a_2026-10.csv"
    dropped = tmp_path / "supplier_a_no_curr.csv"
    with src.open() as f_in, dropped.open("w", newline="") as f_out:
        reader, writer = csv.DictReader(f_in), None
        for row in reader:
            row.pop("Curr")
            if writer is None:
                writer = csv.DictWriter(f_out, fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
    model = FakeClient([])
    result, pauses = run(model, dirs, A, dropped)
    assert result["status"] == "stopped" and pauses == [] and model.prompts == []


def test_model_finding_no_replacement_stops(dirs):
    onboard_a(dirs)
    fix = ColumnFix(replacements=[Replacement(old_column="Net Amount", new_column=None)])
    result, pauses = run(FakeClient([fix]), dirs, A, STATEMENTS / "supplier_a_2026-11_renamed.csv")
    assert result["status"] == "stopped" and pauses == []


def test_wrong_amount_basis_from_model_is_flagged_to_the_reviewer(dirs):
    wrong = B_PROPOSAL.model_copy(update={"amount_basis": "net"})
    _, pauses = run(FakeClient([wrong]), dirs, B, STATEMENTS / "supplier_b_2026-10.xlsx",
                    [{"action": "reject"}])
    assert any("amount_basis is 'net'" in w for w in pauses[0]["warnings"])


def test_reviewer_edit_is_saved(dirs):
    wrong = B_PROPOSAL.model_copy(update={"amount_basis": "net"})
    fixed = {**APPROVE, "edits": {"amount_basis": "gross"}}
    result, _ = run(FakeClient([wrong]), dirs, B, STATEMENTS / "supplier_b_2026-10.xlsx", [fixed])
    assert result["summary"]["matched"] == 11
    assert load_mapping(B, dirs["mappings_dir"]).amount_basis == "gross"


def test_ledger_records_every_call_with_cost(dirs):
    onboard_a(dirs)
    row = ledger.read(dirs["ledger_path"])[0]
    assert row["step"] == "onboard" and row["model"] == "gemini-3.1-flash-lite"
    # 400 input * $0.25/M + 80 output * $1.50/M = $0.00022
    assert float(row["cost_usd"]) == pytest.approx(0.00022)
    assert "within budget" in ledger.summary_table(ledger.read(dirs["ledger_path"]))
