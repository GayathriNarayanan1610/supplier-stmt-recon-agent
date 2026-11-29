# At-scale evaluation

**9,532/9,532 booking results correct** across 3 runs (seeds 7, 11, 23), 934 statements and 10,139 statement lines. Run on 2026-11-29 in 156 s, with no model calls.

**Data.** Real stay dates, nights and nightly rates come from the public Hotel Booking Demand dataset (Antonio, de Almeida & Nunes, 2019, *Data in Brief* 22: 41-49, doi:10.1016/j.dib.2018.11.126, open-access CC BY). Each run samples 3,000 non-cancelled bookings and spreads them across 12 invented suppliers using 6 statement layouts.

**Method.** Every trap is planted at a known rate, so the right status of every booking is known in advance. Each statement is read with its correct mapping by the production `reconcile()`. This tests the plain-code engine at volume. It is not an independent accuracy claim, because the traps are ours; the model's mapping accuracy is measured separately in `scripts/eval_mapping_live.py`.

## Results by status (seed 7)

| Status | Expected | Precision | Recall |
| --- | --- | --- | --- |
| amount_mismatch | 190 | 100.0% | 100.0% |
| currency_mismatch | 78 | 100.0% | 100.0% |
| duplicate_on_statement | 75 | 100.0% | 100.0% |
| matched | 2304 | 100.0% | 100.0% |
| missing_in_internal | 119 | 100.0% | 100.0% |
| missing_on_statement | 244 | 100.0% | 100.0% |
| partially_billed | 109 | 100.0% | 100.0% |
| unreadable_row | 52 | 100.0% | 100.0% |

## Results by layout (seed 7)

| Layout | Correct |
| --- | --- |
| V1 net, currency column | 545/545 |
| V2 gross, currency inside amount, totals line | 585/585 |
| V3 French, decimal comma, currency only in header | 510/510 |
| V4 upper-case codes, no thousands separator | 509/509 |
| V5 price, tax and total; billed on total | 536/536 |
| V6 spaced thousands, comma decimal, currency after | 486/486 |

## What happens with a wrong mapping

Each statement is read again with a deliberately wrong mapping. A **silent error** is a booking reported "matched" that should not be: the result a Finance user would trust without looking.

| Seed | Wrong mapping | Bookings that should match | Silently matched | Flagged instead | Meaning check caught the swap |
| --- | --- | --- | --- | --- | --- |
| 7 | net and gross swapped | 2,304 | 0 | 2,304 | 249/249 statements |
| 7 | wrong decimal separator | 2,304 | 0 | 2,304 | not applicable: the amounts no longer parse, so every line is flagged |
| 11 | net and gross swapped | 2,311 | 0 | 2,311 | 250/254 statements |
| 11 | wrong decimal separator | 2,311 | 0 | 2,311 | not applicable: the amounts no longer parse, so every line is flagged |
| 23 | net and gross swapped | 2,274 | 0 | 2,274 | 247/248 statements |
| 23 | wrong decimal separator | 2,274 | 0 | 2,274 | not applicable: the amounts no longer parse, so every line is flagged |

False alarms from the meaning check, on statements read with the correct mapping:

- seed 7: 0 of 311 statements
- seed 11: 0 of 312 statements
- seed 23: 0 of 311 statements

**How this changed the design.** The meaning check first required 60% of rows to match the other basis. On these statements it caught only 206 of 249 swaps (83%): split lines and credit notes match neither basis, so a real swap rarely reached 60%. It now looks for contrast instead: at least 3 rows and 30% match the other basis while 10% or fewer match the saved one, and it checks every row because it costs no tokens. That catches the figures above with no false alarms. A statement with fewer than 5 of our bookings cannot be checked this way; such a swap still shows up as amount mismatches, never as silent matches.
