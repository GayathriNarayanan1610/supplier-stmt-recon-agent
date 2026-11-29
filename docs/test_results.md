# Test set results

Run on 2026-11-29 with `python scripts/eval_report.py`. **Pass rate: 27/27.**

19 row cases send one statement line through the real reconciliation code. 8 layout cases send a whole file through the agent with a fake model, so the number of model calls can be checked exactly.

| Case | What it checks | Trap | Expected | Actual | Result |
| --- | --- | --- | --- | --- | --- |
| R01 | Exact match | - | matched | matched | pass |
| R02 | Thousands separator | 4 thousands separator | matched | matched | pass |
| R03 | Supplier bills 5.00 more (scenario line) | - | amount_mismatch | amount_mismatch | pass |
| R04 | Lowercase reference, no hyphen; currency inside amount | 1 reference format + 2 currency in amount | matched | matched | pass |
| R05 | Currency written after the amount | 2 currency in amount | matched | matched | pass |
| R06 | Gross supplier billing our net amount | 3 net vs gross | amount_mismatch | amount_mismatch | pass |
| R07 | Billed booking we have no record of (scenario line) | - | missing_in_internal | missing_in_internal | pass |
| R08 | Right amount, wrong currency | - | currency_mismatch | currency_mismatch | pass |
| R09 | TOTAL line at the bottom of the statement | - | unreadable_row | unreadable_row | pass |
| R10 | Blank amount | - | unreadable_row | unreadable_row | pass |
| R11 | Unknown currency code | - | unreadable_row | unreadable_row | pass |
| R12 | Another supplier's booking on this statement | - | missing_in_internal | missing_in_internal | pass |
| R13 | Sub-cent difference rounds to a match | - | matched | matched | pass |
| R14 | Reference with spaces and mixed case | 1 reference format | matched | matched | pass |
| R15 | European format with a thousands point | European number format | matched | matched | pass |
| R16 | Split billing over two lines | split lines | matched | matched | pass |
| R17 | Deposit only: two lines under our amount | split lines | partially_billed | partially_billed | pass |
| R18 | Overbilled, then a credit note | credit note | matched | matched | pass |
| R19 | Decimal comma read with a point setting | European number format | unreadable_row | unreadable_row | pass |
| L01 | Repeat run, same layout | - | reconciled, 0 model call(s) | reconciled, 0 model call(s) | pass |
| L02 | Columns reordered and header case changed | - | reconciled, 0 model call(s) | reconciled, 0 model call(s) | pass |
| L03 | Renamed amount column: stop and ask | - | paused, 1 model call(s) | paused, 1 model call(s) | pass |
| L04 | Currency column removed, nothing to replace it | - | stopped, 0 model call(s) | stopped, 0 model call(s) | pass |
| L05 | Extra column added, mapped columns intact | - | reconciled, 0 model call(s) | reconciled, 0 model call(s) | pass |
| L06 | Duplicate booking line on the statement | - | reconciled, 0 model call(s) | reconciled, 0 model call(s) | pass |
| L07 | Same headers, amounts switched from net to gross | - | paused, 0 model call(s) | paused, 0 model call(s) | pass |
| L08 | Prompt injection and an email in a new supplier's file | - | paused, 1 model call(s) | paused, 1 model call(s) | pass |
