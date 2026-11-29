# Decision log

These are the five choices that shaped the agent most. Each one names the option I rejected and why. The two marked **least sure** are the ones I'd most like to discuss.

## 1. The model maps columns once; plain code does everything else

**Chosen:** one model call per new supplier, to propose the column mapping, plus one small call when a mapped column disappears. Each call sees the header and 3 sample rows. A fix sees only the missing column names and 3 values from each new column. Matching, parsing, money and layout detection are plain code.

**Rejected:** asking the model to reconcile, or sending it the whole file. Reconciliation must be exact and repeatable, and it runs daily. Sending the whole file buys nothing: on the demo files, 3 rows instead of the full file cut onboarding from 1,200 to 506 tokens (58%), and both mappings were still correct.

**Result:** a repeat run makes 0 model calls, and the full demo used 778 of the 10,000-token budget with prompt v2 (636 with v1).

## 2. Code checks the model's proposal before a person sees it

**Chosen:** before the approval prompt, code checks four things:
- every proposed column exists;
- the sample references, amounts and currencies can be read;
- the sample amounts agree with our own bookings;
- the agreement is with the net or gross basis the model chose.

If the model says "net" but 8 of 9 sample rows match our gross amounts, the reviewer sees that in plain words.

**Rejected:** showing the raw proposal and relying on the reviewer. Trap 3 (net vs tax-inclusive amounts) looks right at a glance and gives wrong results on every row. These checks cost 0 tokens and turn the approval into a decision based on evidence.

## 3. A missing mapped column stops the run; a new extra column only warns *(least sure)*

**Chosen:** if a column the mapping uses is gone, the run stops and asks a person. That costs one small model call to suggest the replacement, or no call if nothing could replace it. If the file just gains a new column, the run continues and reports it.

**Rejected:** stopping on any header change. An extra column can't change which values we read, so stopping would cost Finance a review for nothing.

**Why I'm unsure:** a new column can be a sign of a deeper change. For example, a supplier adds "Amount (Gross)" because "Amount" just became net. The header fingerprint can't see a change in meaning. I have since built a 0-token meaning check (item 8) that catches a net/gross switch even when the headers look fine. A switch of *currency* under the same header would still only show up as currency mismatches, not as a paused run.

## 4. gemini-3.1-flash-lite, not the cheapest or the strongest model *(least sure)*

**Chosen:** gemini-3.1-flash-lite, about $0.00018 per onboarding.

**Rejected:**
- **gemini-3.5-flash:** about 5x the cost, and no accuracy gain. It got 8/8 on the harder layouts; so did Flash-Lite, which then got 12/12 once two injection attempts, guest data and a European format were added (prompt v2).
- **gemini-2.5-flash-lite:** about 3.4x cheaper, and also 8/8.

**Why I'm unsure:** the cheaper model lost nothing I could measure. I kept 3.1 because 2.5 is an older generation (Google has already shut down 2.0), because the saving is under one cent a month at 50 suppliers, and because 8 test layouts is a small sample. With real supplier headers and higher volume, I'd re-run `scripts/eval_mapping_live.py` and could switch with one line in `.env`.

## 5. LangGraph for the approval pause; Gemini called directly

**Chosen:** a small LangGraph graph. Its `interrupt()` pauses the run at the approval step, keeps the state in a checkpointer, and resumes with the person's decision. The model is called directly through the Gemini SDK with a JSON schema, so the answer is typed and validated.

**Rejected:**
- **The Claude Agent SDK.** It runs only Claude models, and its agent loop sends tool definitions on every turn, spending tokens on a task with one decision.
- **A plain script.** It works, but the approval pause and resume would be hand-built.

LangGraph adds no tokens. It holds the flow, and the routing is plain code.

## Decisions behind the additions (beyond the brief)

### 6. A statement period chosen by the person, not inferred

**Chosen:** `--period 2026-10`, or a month picker on the page. Only bookings with a check-in in that month can be "missing on statement".

**Rejected:** inferring the month from dates in the file. Suppliers bill late stays and corrections on later statements, so the dates in a file don't reliably say which bookings it should contain. An explicit choice is one click and easy to audit.

### 7. Lines grouped per booking; a new "partially billed" status

**Chosen:** lines with the same reference are summed and compared once. The same line repeated is a duplicate. Several lines totalling less than our amount (a deposit, or a discount line) is **partially billed**. A credit note nets off against its invoice line.

**Rejected:**
- **Flagging every repeated reference as a duplicate**, as the first version did. Split billing is normal, and flagging it would bury the real duplicates.
- **Reporting shortfalls as plain amount mismatches.** "Partially billed" tells Finance to expect another line, not to dispute the price.

### 8. A meaning check that looks for contrast, tuned on the at-scale evaluation

**Chosen:** on every run, every row is compared with our net and gross amounts at no token cost. The run pauses when at least 3 rows and 30% match the *other* basis while 10% or fewer match the saved one.

**Rejected:** my first rule, which required 60% of rows to match the other basis. The at-scale evaluation showed it caught only 206 of 249 swaps (83%), because split lines and credit notes match neither basis. The contrast rule catches 746 of 751 across three seeds, with 0 false alarms on 934 correct statements. This is the clearest case of the evaluation changing the design.

### 9. Prompt injection: redact and flag, with several layers behind it

**Chosen:** text that looks like instructions is replaced before the model sees it, and listed for the reviewer. The run continues. Behind that: the model has no tools, its answer is schema-checked, it may only name real columns, code checks the mapping against our bookings, and a person approves.

**Rejected:**
- **Stopping the run on any suspicious text:** safest, but a false alarm on an innocent note would block Finance.
- **Flagging without removing:** it shows the risk without reducing it.

**Limit:** the scanner is a list of patterns, so it will miss some attacks. It is one layer, not the defence. The tests check that normal statement text (`acompte`, `Total (Incl. Tax)`) is not flagged.

**Cost:** the cleaning itself is plain code. The prompt changes that came with it (an "outside data" instruction, data markers, two more answer fields) add 23% per onboarding: 264 to 325 tokens, about $0.00004 per new supplier. I think that is clearly worth paying.

### 10. Public data for evaluation: real bookings, our own traps

**Chosen:** the Hotel Booking Demand dataset (Antonio, de Almeida & Nunes, 2019; about 119,000 real bookings; open-access CC BY data article), for realistic stay dates, nights and rates at volume. Traps are planted at known rates, so every expected status is known.

**Rejected:**
- **Valentine and GitTables:** schema-matching and table corpora built for data-lake matching, not supplier statements, and far larger to download than useful here.
- **Receipt datasets like SROIE:** scanned images, which this agent doesn't read.

**Limit:** because the traps are mine, 100% correct proves robustness at volume, not independent accuracy. The meaningful numbers are the wrong-mapping results: 0 silent matches.

## Assumptions and data choices

- **The internal bookings file stores net and gross amounts**, not one amount plus a tax rate. Stored values can be audited, while tax rates vary by country and date. The brief's example file has a single amount column, so this is a deliberate difference.
- **The internal file holds every booking with a check-in date.** "Missing on statement" uses the period chosen for the run (decision 6).
- **Tolerance is 0.01** in the statement currency. A sub-cent difference counts as a match (test R13). Finance may want exact-only.
- **The supplier's name is given on the command line**, because the person running it knows who sent the file. The model is never asked who the supplier is.
