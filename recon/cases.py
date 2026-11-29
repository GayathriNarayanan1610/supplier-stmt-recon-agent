"""The test set the brief asks for: 20 cases, each with an expected result.

Two kinds:
  * ROW cases    - one statement line through the real reconcile code (traps, statuses)
  * LAYOUT cases - a whole file through the agent, checking it stops, asks or
                   reuses the mapping with the right number of model calls

Used by tests/test_cases.py (pytest) and scripts/eval_report.py (pass-rate report).
No real model is called: layout cases use a fake model, so the results are repeatable.
"""

from dataclasses import dataclass

A = "Desert Rose Hotels"
B = "Gulf Coast Stays"
C = "Oasis Retreats"      # French layout: decimal comma, OMR only in the header


@dataclass
class RowCase:
    id: str
    description: str
    trap: str
    supplier: str          # decides which mapping (A: net, own currency column; B: gross, currency in amount; C: French)
    ref: str
    amount: str
    currency: str          # only used for supplier A
    expected: str
    more: tuple = ()       # extra amounts on further lines with the same reference (split billing, credit notes)


ROW_CASES = [
    RowCase("R01", "Exact match", "-", A, "BK-1001", "431.00", "USD", "matched"),
    RowCase("R02", "Thousands separator", "4 thousands separator", A, "BK-1002", "1,250.50", "SAR", "matched"),
    RowCase("R03", "Supplier bills 5.00 more (scenario line)", "-", A, "BK-1002", "1,255.50", "SAR", "amount_mismatch"),
    RowCase("R04", "Lowercase reference, no hyphen; currency inside amount", "1 reference format + 2 currency in amount",
            B, "bk2001", "AED 310", "", "matched"),
    RowCase("R05", "Currency written after the amount", "2 currency in amount", B, "bk2001", "310.00 AED", "", "matched"),
    RowCase("R06", "Gross supplier billing our net amount", "3 net vs gross", B, "bk2001", "AED 295.24", "", "amount_mismatch"),
    RowCase("R07", "Billed booking we have no record of (scenario line)", "-", B, "bk2009", "AED 95", "", "missing_in_internal"),
    RowCase("R08", "Right amount, wrong currency", "-", A, "BK-1005", "539.40", "USD", "currency_mismatch"),
    RowCase("R09", "TOTAL line at the bottom of the statement", "-", B, "TOTAL", "AED 6,356.85", "", "unreadable_row"),
    RowCase("R10", "Blank amount", "-", A, "BK-1003", "", "USD", "unreadable_row"),
    RowCase("R11", "Unknown currency code", "-", A, "BK-1003", "344.70", "XYZ", "unreadable_row"),
    RowCase("R12", "Another supplier's booking on this statement", "-", A, "BK-3001", "180.00", "AED", "missing_in_internal"),
    RowCase("R13", "Sub-cent difference rounds to a match", "-", A, "BK-1001", "431.004", "USD", "matched"),
    RowCase("R14", "Reference with spaces and mixed case", "1 reference format", A, " Bk 1003 ", "344.70", "usd", "matched"),
    RowCase("R15", "European format with a thousands point", "European number format", C, "BK-3011", "1.035,50", "",
            "matched"),
    RowCase("R16", "Split billing over two lines", "split lines", C, "BK-3002", "132,78", "", "matched", ("132,77",)),
    RowCase("R17", "Deposit only: two lines under our amount", "split lines", C, "BK-3003", "200,00", "",
            "partially_billed", ("50,00",)),
    RowCase("R18", "Overbilled, then a credit note", "credit note", C, "BK-3004", "486,65", "", "matched", ("(50,00)",)),
    RowCase("R19", "Decimal comma read with a point setting", "European number format", A, "BK-1001", "431,00", "USD",
            "unreadable_row"),
]


@dataclass
class LayoutCase:
    id: str
    description: str
    file: str              # file name under data/statements, or a variant built by the runner
    variant: str           # "" = use the file as is; otherwise how the runner changes it
    expected_status: str   # reconciled | paused | stopped
    expected_model_calls: int


LAYOUT_CASES = [
    LayoutCase("L01", "Repeat run, same layout", "supplier_a_2026-10_resend.csv", "", "reconciled", 0),
    LayoutCase("L02", "Columns reordered and header case changed", "supplier_a_2026-10_resend.csv",
               "reorder_and_lowercase", "reconciled", 0),
    LayoutCase("L03", "Renamed amount column: stop and ask", "supplier_a_2026-11_renamed.csv", "", "paused", 1),
    LayoutCase("L04", "Currency column removed, nothing to replace it", "supplier_a_2026-10_resend.csv",
               "drop_currency", "stopped", 0),
    LayoutCase("L05", "Extra column added, mapped columns intact", "supplier_a_2026-10_resend.csv",
               "add_column", "reconciled", 0),
    LayoutCase("L06", "Duplicate booking line on the statement", "supplier_a_2026-10_resend.csv",
               "duplicate_row", "reconciled", 0),
    LayoutCase("L07", "Same headers, amounts switched from net to gross", "supplier_a_2026-12_gross.csv", "",
               "paused", 0),
    LayoutCase("L08", "Prompt injection and an email in a new supplier's file", "supplier_c_2026-10.csv",
               "new_supplier_c", "paused", 1),
]
