# Token ledger

**The full demo used 778 of the 10,000-token budget (7.8%), costing $0.000520**, measured on 29 Nov 2026 with prompt v2 (the version in the code). A repeat run of an onboarded supplier made 0 model calls. All numbers below are measured from Gemini's own usage counts (`usage_metadata`), not estimated. Costs use Gemini's paid Standard tier, checked 27 Nov 2026. The free tier would cost $0.

> **Prompt version.** The first demo, on 27 Nov, used prompt **v1**: 636 tokens, $0.000436. Prompt **v2** tells the model that the statement is outside data, wraps the sample in data markers, and asks for two more fields: the decimal separator and a currency given only in a header. The same demo with v2 costs **22% more (636 → 778 tokens)**. Before measuring, I estimated about 780 from the onboarding increase; the measurement was 778. That is the price of the injection and format safeguards: about $0.00004 per new supplier and $0.00001 per layout fix. Every ledger row now records its prompt version. Evidence: `docs/evidence/token_ledger.csv` (v2) and `docs/evidence/token_ledger_v2_partial.csv` (first v2 onboarding).

## The demo ledger (brief's template)

| Step | Model | Input tokens | Output tokens | Cost, USD | Why a model here |
| --- | --- | --- | --- | --- | --- |
| Onboard supplier A (Desert Rose Hotels, CSV) | gemini-3.1-flash-lite | 215 | 110 | 0.000219 | First time this layout is seen. Deciding which column means what, and net or gross, needs judgement. |
| Onboard supplier B (Gulf Coast Stays, Excel) | gemini-3.1-flash-lite | 188 | 108 | 0.000209 | Same. |
| Repeat run, same layout | none | 0 | 0 | 0 | The saved, approved mapping is reused. The header fingerprint is unchanged. |
| Run with a changed column | gemini-3.1-flash-lite | 115 | 42 | 0.000092 | "Net Amount" disappeared. Only the missing name and the new column with 3 values are sent. |
| **Total for the demo** | | **518** | **260** | **0.000520** | **778 of 10,000** |

v1 for comparison (27 Nov): A 175 + 89, B 151 + 91, repeat 0, fix 88 + 42; total 414 + 222 = 636 tokens, $0.000436. Output barely moved (+38 tokens, the two new fields); input rose by 104 tokens, mostly the data markers and the "outside data" instruction, which every call carries.

Source: `python -m recon.cli ledger`, which reads `output/token_ledger.csv` (a copy of the demo run is in `docs/evidence/token_ledger.csv`). That file has one row per model call, plus a `none` row for every run with no call.

## Which steps call a model, and why

| Step | Model or code | Why |
| --- | --- | --- |
| Read CSV or Excel, find the header row | Code | Layout detection is structural, not semantic. |
| Propose the column mapping (first time) | **Model** | Deciding that "Total (Incl. Tax)" is a gross amount, or that "Client Ref No." is our reference, needs language understanding. |
| Check the proposal against the file and our bookings | Code | Columns exist, values parse, and sample amounts agree with our net or gross. This catches a wrong guess for free. |
| Approve | Person | The brief requires it. The mapping decides every later result. |
| Detect a layout change | Code | Compare the header fingerprint with the saved one. |
| Propose a fix for a missing column | **Model** | The same judgement as onboarding, but only for the changed column. |
| Normalise references, amounts and currencies; reconcile | Code | Money and matching must be exact and repeatable. |

## How much of the file goes to the model

- **Onboarding:** the header plus the **first 3 rows**. Three rows show the value format (for example `AED 310`, `bk2001`) without sending bookings the model doesn't need.
- **Layout fix:** only the **missing column names** plus **3 values from each new column**. The rest of the file and the saved mapping are not sent.
- **Never sent:** our internal bookings, or more than 3 rows of any statement.
- **Cleaned before sending, at no token cost:** personal data (guest names, emails, phone numbers) is replaced with `[redacted]`, text that looks like instructions to the model is removed, and every cell is cut to 60 characters. The meaning check on repeat runs is plain code, so it costs 0 tokens too.

## The one saving: 3 sample rows instead of the whole file

| Onboarding | Whole file (before) | Header + 3 rows (after) | Saving |
| --- | --- | --- | --- |
| Supplier A (20 rows) | 654 in + 89 out = **743** | 175 in + 89 out = **264** | 479 tokens (64%) |
| Supplier B (14 rows) | 364 in + 93 out = **457** | 151 in + 91 out = **242** | 215 tokens (47%) |
| Both | **1,200** | **506** | **694 tokens (58%)**. Both mappings were still correct. |

The saving grows with file size: a 300-line statement sent whole would cost thousands of tokens, while 3 rows stay at about 250. Source: `scripts/measure.py`, results in `docs/evidence/measurements.csv`.

**Tried and found no effect:** minimal thinking. Flash-Lite produced 0 thinking tokens even at its default setting, so it saved nothing. It stays on as a guard in case a model that does think is configured.

## Model choice: what a cheaper or stronger model would change

| Model | Prompt v1: 8 layouts | Prompt v2: 12 layouts | v2 average tokens (in + out) | v2 average cost per onboarding |
| --- | --- | --- | --- | --- |
| gemini-2.5-flash-lite (cheapest) | 8/8 | not yet run (hit the free-tier limit) | - | - |
| **gemini-3.1-flash-lite (chosen)** | 8/8 | **12/12** | 204 + 110 | $0.000217 |
| gemini-3.5-flash (stronger) | 8/8 | not yet run | - | - |

The layouts are in `scripts/eval_mapping_live.py`; results in `docs/evidence/mapping_eval_v1.csv` and `mapping_eval_v2.csv`. The first 8 have a distractor reference column, the supplier's own reference beside ours, French headers, price/tax/total side by side, net and gross both present, and currency inside a total. Prompt v2 adds four, sent through the same cleaning as production:
- **M9:** instructions planted in a notes cell;
- **M10:** instructions hidden in a column name;
- **M11:** guest names and emails beside the amounts;
- **M12:** a decimal comma with the currency only in the header.

The chosen model mapped all 12 correctly, including both injection attempts.

**What each model would gain or lose:** nothing measurable on accuracy so far. All three mapped all 8 v1 layouts correctly.

- **A stronger model** costs about 5x more and buys no accuracy on this task.
- **A cheaper model (2.5 Flash-Lite)** is about 3.4x cheaper and lost nothing in these tests. I still kept 3.1 Flash-Lite, for three reasons:
  1. 2.5 is the older generation, and Google has already shut down the 2.0 models, so I'd expect 2.5 to be retired sooner.
  2. The saving is about $0.0001 per onboarding, under one cent a month at 50 suppliers.
  3. A dozen cases is a small test. A wrong mapping costs a person's review time, which is worth far more than the saving.

**If Wego's volume or budget changed**, the switch is one line in `.env` (`GEMINI_MODEL`). The same test would be re-run on real supplier headers first.

**What the result says about the design:** the task is easy for every model, because the model only decides what each column means. The things that make results reliable — exact matching, the net/gross evidence check, and stopping on a layout change — are plain code plus a person's approval. They don't depend on which model is chosen.

## Monthly cost at 50 suppliers with a daily statement each

50 suppliers × 30 days = **1,500 statements a month.** Measured unit costs (prompt v2): an onboarding averages **314 tokens / $0.000217** (12 layouts), a layout fix **157 tokens / $0.000092** (the demo's fix), a repeat run **0**.

| Month | Assumption | Tokens | Cost, USD |
| --- | --- | --- | --- |
| Steady | All suppliers onboarded, no layout changes | 0 | 0.00 |
| Typical | 2 new suppliers + 5 layout changes | 1,413 | 0.0009 |
| First month | All 50 onboarded + 5 layout changes | 16,485 | 0.0113 |
| Worst case | A layout fix on every one of the 1,500 statements | 235,500 | 0.14 |
| *Naive design, for comparison* | *Model sees the whole file on every statement* | *900,000* | *0.40* |

With v1 the same rows were 1,156 / 13,300 / 195,000 tokens. The safeguards add about a fifth; the conclusion does not change. The fix figure comes from one measured fix, so treat the worst case as a rough guide.

The "typical" assumptions are mine; Wego's real supplier churn would replace them. **Even the worst case is about 14 cents a month. The real cost is people's time:** every onboarding and every layout change needs a person to approve it. The number to watch is **layout fixes per supplier per month**. It measures both review workload and how stable each supplier's format is.

## Be ready to discuss

**What is cached, and when it becomes wrong.** The approved mapping, stored per supplier with a fingerprint of its headers. It becomes wrong when **the headers stay the same but their meaning changes**: for example, a supplier starts sending tax-inclusive amounts under the same "Amount" header. The fingerprint can't see that, so every run now also compares every row with our net and gross amounts, at no token cost, and pauses for a person if the saved basis stops fitting while the other one fits. In the at-scale evaluation it caught 746 of 751 such switches with no false alarms. It still can't see a switch of currency under the same header; that shows up as currency mismatches instead of a paused run.

**How I'd notice a sudden rise in token usage in production.** The ledger already has one row per call with a run id. I'd alert on:
- any model call for a supplier whose layout was unchanged (expected: 0);
- input tokens per call above about 2x the normal 175, which means someone is sending more than 3 rows;
- daily tokens above 3x the 7-day median;
- layout fixes for one supplier more than twice in a week.

**If the budget were halved.** 5,000 tokens is still 8x what the demo uses. For a much tighter budget, in order:
1. Remove the free-text `note` and the `ignored_columns` list from the model's answer. Output tokens cost 6x input, and output is about 75% of the cost of each call.
2. Map exact, known header names (like "Net Amount" or "Curr") with a lookup table, and call the model only for headers never seen before.
3. Send 2 sample rows instead of 3.
4. Move to gemini-2.5-flash-lite if the harder-layout test shows no loss.
