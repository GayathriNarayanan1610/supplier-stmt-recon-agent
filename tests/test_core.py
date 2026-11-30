"""Phase 1 unit tests: normalisers, layout check and reconciliation. No model calls.

Run:  python -m pytest -q
"""

from decimal import Decimal
from pathlib import Path

import pytest

from recon.loaders import load_internal_bookings, load_statement
from recon.mapping import Mapping, check_layout, fingerprint, load_mapping, save_mapping
from recon.normalise import normalise_currency, normalise_ref, parse_amount
from recon.reconcile import reconcile, summarise

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

A_HEADERS = ["Reference", "Net Amount", "Curr", "Stay Date"]
B_HEADERS = ["Client Ref No.", "Total (Incl. Tax)", "Hotel"]


@pytest.fixture(scope="module", autouse=True)
def generated_data():
    if not (DATA / "internal_bookings.csv").exists():
        import subprocess, sys
        subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_data.py")], check=True)


@pytest.fixture
def mapping_a():
    return Mapping(supplier="Desert Rose Hotels", ref_column="Reference", amount_column="Net Amount",
                   currency_column="Curr", amount_basis="net", ignored_columns=["Stay Date"],
                   header_fingerprint=fingerprint(A_HEADERS))


@pytest.fixture
def mapping_b():
    return Mapping(supplier="Gulf Coast Stays", ref_column="Client Ref No.",
                   amount_column="Total (Incl. Tax)", currency_in_amount=True, amount_basis="gross",
                   ignored_columns=["Hotel"], header_fingerprint=fingerprint(B_HEADERS))


# --- Trap 1: reference format -------------------------------------------------
@pytest.mark.parametrize("raw", ["bk2001", "BK-2001", " Bk 2001 ", "bk_2001", "BK/2001"])
def test_reference_spellings_become_one(raw):
    assert normalise_ref(raw) == "BK-2001"


def test_totals_line_is_not_a_reference():
    assert normalise_ref("TOTAL") is None


# --- Traps 2 and 4: currency inside amount, thousands separator --------------
@pytest.mark.parametrize("raw, amount, currency", [
    ("1,250.50", "1250.50", None),
    ("AED 310", "310.00", "AED"),
    ("310.00 AED", "310.00", "AED"),
    ("AED 1,310.5", "1310.50", "AED"),
])
def test_parse_amount(raw, amount, currency):
    assert parse_amount(raw) == (Decimal(amount), currency)


def test_unreadable_amount():
    assert parse_amount("n/a") == (None, None)


def test_unknown_currency_is_not_guessed():
    assert normalise_currency("XYZ") is None


# --- Layout fingerprint and drift ---------------------------------------------
def test_fingerprint_ignores_order_case_and_spacing():
    assert fingerprint(A_HEADERS) == fingerprint(["curr", " net  amount", "STAY DATE", "reference"])


def test_renamed_column_is_detected(mapping_a):
    check = check_layout(mapping_a, ["Reference", "Amount (Net)", "Curr", "Stay Date"])
    assert not check.ok
    assert check.missing == ["Net Amount"]
    assert check.unexpected == ["Amount (Net)"]


def test_missing_column_is_detected(mapping_a):
    check = check_layout(mapping_a, ["Reference", "Net Amount", "Stay Date"])
    assert not check.ok and check.missing == ["Curr"]


def test_mapping_round_trip(tmp_path, mapping_a):
    save_mapping(mapping_a, tmp_path)
    assert load_mapping("Desert Rose Hotels", tmp_path) == mapping_a


# --- Reconciliation on the generated files ------------------------------------
def test_supplier_a_reconciliation(mapping_a):
    statement = load_statement(DATA / "statements/supplier_a_2026-10.csv")
    internal = load_internal_bookings(DATA / "internal_bookings.csv")
    results = reconcile(statement, mapping_a, internal, period="2026-10")
    assert summarise(results) == {"matched": 17, "amount_mismatch": 1, "currency_mismatch": 1,
                                  "missing_in_internal": 1, "missing_on_statement": 1}
    # Without a period, the November booking BK-1021 also counts as missing.
    assert summarise(reconcile(statement, mapping_a, internal))["missing_on_statement"] == 2
    by_ref = {r.booking_ref: r for r in results}
    assert by_ref["BK-1002"].difference == "5.00"


def test_supplier_b_reconciliation_uses_gross_amounts(mapping_b):
    """Trap 3: Supplier B bills tax-inclusive totals, so compare with gross_amount."""
    results = reconcile(load_statement(DATA / "statements/supplier_b_2026-10.xlsx"), mapping_b,
                        load_internal_bookings(DATA / "internal_bookings.csv"))
    assert summarise(results) == {"matched": 11, "amount_mismatch": 1, "missing_in_internal": 1,
                                  "unreadable_row": 1, "missing_on_statement": 2}


def test_wrong_amount_basis_breaks_matching(mapping_b):
    """Shows why amount_basis matters: comparing gross bills with net amounts matches almost nothing."""
    wrong = mapping_b.model_copy(update={"amount_basis": "net"})
    results = reconcile(load_statement(DATA / "statements/supplier_b_2026-10.xlsx"), wrong,
                        load_internal_bookings(DATA / "internal_bookings.csv"))
    assert summarise(results).get("matched", 0) == 0
