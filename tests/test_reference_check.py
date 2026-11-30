"""Reference column judged on reference + amount, not reference alone. No model calls.

The trap: a statement has `Booking Reference` and `Invoice Number`, and some invoice
numbers happen to equal our booking references. A reference-only check would pass the
wrong column. Reference + amount together does not, and a clearly better column blocks approval.
"""

import csv
from pathlib import Path

import pytest
from langgraph.types import Command

from recon.agent import build_agent, new_run
from recon.llm import FakeClient, MappingProposal
from recon.loaders import load_internal_bookings, load_statement
from recon.mapping import Mapping, load_mapping
from recon.validate import BLOCK_PREFIX, blocking_issues, reference_evidence, validate

ROOT = Path(__file__).resolve().parent.parent
A = "Desert Rose Hotels"


@pytest.fixture(scope="module")
def internal():
    path = ROOT / "data" / "internal_bookings.csv"
    if not path.exists():
        import subprocess, sys
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_data.py")], check=True)
    return load_internal_bookings(path)


@pytest.fixture(scope="module")
def bookings(internal):
    ours = internal[internal["supplier"] == A]
    return [(r["booking_ref"], r["net_amount"]) for _, r in ours.head(8).iterrows()]


def write(tmp_path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    path = tmp_path / "statement.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([headers, *rows])
    return path


@pytest.fixture
def collision_file(tmp_path, bookings):
    """8 real bookings. Invoice numbers on 3 rows equal *other* booking references (wrong amounts)."""
    refs = [ref for ref, _ in bookings]
    rows = []
    for i, (ref, net) in enumerate(bookings):
        invoice = refs[(i + 1) % len(refs)] if i < 3 else f"INV-{7700 + i}"
        rows.append([invoice, ref, net, "USD"])
    return write(tmp_path, ["Invoice Number", "Booking Reference", "Amount", "Currency"], rows)


def mapping(ref_column: str) -> Mapping:
    return Mapping(supplier=A, ref_column=ref_column, amount_column="Amount",
                   currency_column="Currency", amount_basis="net")


def test_right_column_passes_cleanly(collision_file, internal):
    assert validate(mapping("Booking Reference"), load_statement(collision_file), internal) == []


def test_colliding_invoice_column_is_blocked(collision_file, internal):
    statement = load_statement(collision_file)
    wrong = mapping("Invoice Number")
    ev = reference_evidence(statement, internal, A, "Invoice Number", "Amount")
    assert ev.refs == 3 and ev.agreed == 0        # references match by coincidence, amounts do not

    warnings = validate(wrong, statement, internal)
    assert warnings[0].startswith(BLOCK_PREFIX) and "'Booking Reference'" in warnings[0]
    assert any("amount agrees on only 0/3" in w for w in warnings)
    assert blocking_issues(wrong, statement, internal)


def test_low_agreement_warns_without_a_rival(tmp_path, bookings, internal):
    """Only the invoice column exists: nothing better to point to, so warn but do not block."""
    refs = [ref for ref, _ in bookings]
    rows = [[refs[(i + 1) % len(refs)], net, "USD"] for i, (_, net) in enumerate(bookings[:4])]
    statement = load_statement(write(tmp_path, ["Invoice Number", "Amount", "Currency"], rows))
    wrong = mapping("Invoice Number")
    warnings = validate(wrong, statement, internal)
    assert any("may hold another ID" in w for w in warnings)
    assert not blocking_issues(wrong, statement, internal)


def test_split_lines_still_agree(tmp_path, bookings, internal):
    """Amounts are summed per reference, so a booking billed in two lines is not a false alarm."""
    rows = []
    for ref, net in bookings[:5]:
        half = round(float(net) / 2, 2)
        rows += [[ref, f"{half:.2f}", "USD"], [ref, f"{float(net) - half:.2f}", "USD"]]
    statement = load_statement(write(tmp_path, ["Booking Reference", "Amount", "Currency"], rows))
    ev = reference_evidence(statement, internal, A, "Booking Reference", "Amount")
    assert ev.refs == 5 and ev.agreed == 5
    assert validate(mapping("Booking Reference"), statement, internal) == []


def test_agent_refuses_to_save_a_blocked_mapping(tmp_path, collision_file):
    """Even if a caller ignores the warning and sends 'approve', nothing is saved."""
    dirs = {"mappings_dir": tmp_path / "mappings", "ledger_path": tmp_path / "ledger.csv",
            "output_dir": tmp_path / "output"}
    wrong = MappingProposal(ref_column="Invoice Number", amount_column="Amount", currency_column="Currency",
                            currency_in_amount=False, amount_basis="net", ignored_columns=["Booking Reference"],
                            note="")
    agent = build_agent(FakeClient([wrong]), **dirs)
    state, config = new_run(A, str(collision_file))
    paused = agent.invoke(state, config)
    assert paused["__interrupt__"][0].value["warnings"][0].startswith(BLOCK_PREFIX)

    result = agent.invoke(Command(resume={"action": "approve", "approver": "test"}), config)
    assert result["status"] == "blocked" and "nothing was saved" in result["message"]
    assert load_mapping(A, dirs["mappings_dir"]) is None