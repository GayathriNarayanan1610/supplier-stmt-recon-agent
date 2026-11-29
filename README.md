# Supplier statement reconciliation agent

The agent learns each hotel supplier's statement layout once, with a person's approval, then reconciles that supplier's statements with no model calls. When a later file renames or drops a column it uses, it **stops and asks** instead of guessing. It also stops when the headers stay the same but the amounts change meaning (net to gross); that check uses plain code, not the model.

| Result | Measured |
| --- | --- |
| Full demo (2 onboardings, 1 repeat run, 1 changed-column run) | **778 of 10,000 tokens**, $0.000520 (prompt v2; v1 was 636 — see [token ledger](docs/token_ledger.md)) |
| Repeat run with nothing changed | **0 model calls** |
| Test set | **27/27 cases pass** ([docs/test_results.md](docs/test_results.md)) |
| At-scale evaluation on 3,000 real bookings × 3 seeds | **9,532/9,532 correct**; **0 silent errors** under deliberately wrong mappings ([docs/eval_at_scale.md](docs/eval_at_scale.md)) |
| Unit, flow, security, rate-limit and UI tests | 103 pass (`pytest`) |

Written for the Wego SDE – AI & Automations take-home: Mission 1 is built here, and Missions 2 and 3 are one-page sketches in `docs/`. The brief's core is the first three sections below. The section [Beyond the brief](#beyond-the-brief) covers what I added afterwards, and is marked so it can be judged separately.

## Run it (under 10 minutes)

Needs Python 3.11+ and a Gemini API key; the free tier from [Google AI Studio](https://aistudio.google.com) is enough for the dummy data. The tests need no key.

```bash
python -m venv .venv
.venv\Scripts\activate                 # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env                   # Windows: copy .env.example .env — then paste your key into .env
python scripts/generate_data.py        # creates the dummy bookings and statements in data/
python -m pytest -q                    # 103 passed
python scripts/eval_report.py          # the 27-case test set and its pass rate
```

### The page (for Finance)

```bash
streamlit run app.py
```

Pick a supplier, a statement (or upload one) and the statement month, then press **Run**. When a run pauses, the proposed mapping appears as a form: each column has sample values, and the checks turn red or green as you change it. Enter your name and approve. The **Token ledger** tab shows tokens against the 10,000 budget. The **Mapping history** tab shows every approved version: who approved it, when, why it paused, and what they changed.

### The demo from the command line

```bash
python -m recon.cli reset
python -m recon.cli run --supplier "Desert Rose Hotels" --period 2026-10 --file data/statements/supplier_a_2026-10.csv
python -m recon.cli run --supplier "Gulf Coast Stays"   --period 2026-10 --file data/statements/supplier_b_2026-10.xlsx
python -m recon.cli run --supplier "Desert Rose Hotels" --period 2026-10 --file data/statements/supplier_a_2026-10_resend.csv
python -m recon.cli run --supplier "Desert Rose Hotels" --period 2026-10 --file data/statements/supplier_a_2026-11_renamed.csv
python -m recon.cli ledger
```

1. **Onboard A and B.** The agent shows its proposed mapping with sample values and the result of its own checks. You approve, edit (for example `amount_basis=gross`) or reject.
2. **Repeat run.** The saved mapping is reused with 0 model calls.
3. **Renamed column.** The run stops with `LAYOUT CHANGED: ['Net Amount'] missing`, asks the model about that one column only, and waits for your approval.
4. **Ledger.** The brief's ledger template, filled with this run's measured numbers.

Two more runs show the additions:

```bash
python -m recon.cli run --supplier "Desert Rose Hotels" --period 2026-10 --file data/statements/supplier_a_2026-12_gross.csv
python -m recon.cli run --supplier "Oasis Retreats"     --period 2026-10 --file data/statements/supplier_c_2026-10.csv
```

5. **Same headers, new meaning.** Supplier A now sends gross amounts under "Net Amount". The run pauses with "19/19 sample rows now match our gross amounts", using 0 model calls.
6. **A hard new supplier.** French headers, decimal commas, OMR only in a header, split lines, a credit note, a duplicate, a guest email and a prompt-injection attempt. The model never sees the email or the attack text, and the reviewer gets a security list.

Each run writes its result to `output/<file>_result.csv`, with one status per booking: matched, amount mismatch, **partially billed**, currency mismatch, duplicate, missing in our records, missing on the statement, or unreadable.

## How it works

```mermaid
flowchart LR
    F[Statement<br/>CSV or Excel] --> L[Load, fingerprint headers,<br/>scan for suspicious text]
    L -->|new supplier| P[Model proposes mapping<br/>header + 3 cleaned rows]
    L -->|mapped column missing| X[Model proposes fix<br/>changed columns only]
    L -->|amounts changed meaning| D[Plain code proposes<br/>the other basis: 0 calls]
    L -->|missing, nothing to replace it| S[Stop: 0 calls]
    L -->|nothing changed| R
    P --> C[Code checks the proposal<br/>against the file and our bookings]
    X --> C
    D --> C
    C --> A{Person approves?}
    A -->|yes| M[(Saved mapping<br/>+ audit history)] --> R[Reconcile<br/>plain code]
    A -->|no| N[Stop: nothing reconciled]
    R --> O[Result + token ledger]
```

- **Model:** gemini-3.1-flash-lite, only for proposing a mapping and proposing a fix. Everything else is plain Python.
- **Flow:** a small LangGraph graph. Its `interrupt()` pauses the run for approval and resumes it with the decision.
- **The four traps in the brief's examples, and where each is handled:**

| Trap | Example | Handled by |
| --- | --- | --- |
| Reference spelled differently | `bk2001` vs `BK-2001` | `normalise_ref`: one canonical form |
| Currency inside the amount | `AED 310`, no currency column | `parse_amount` + `currency_in_amount` in the mapping |
| Net vs tax-inclusive amounts | Supplier A net, Supplier B gross | `amount_basis` in the mapping; code checks it against our net and gross amounts |
| Thousands separator | `1,250.50` | `parse_amount` |

## Beyond the brief

These were added after the core build, at the reviewer-facing cost of more code to explain. Each is covered by the tests and the decision log.

### Reconciliation

| Addition | What it does |
| --- | --- |
| Statement period | `--period 2026-10` (or the month picker). Only bookings with a check-in in that month can be "missing on statement". Without a period, every booking counts, and the result says so. |
| European formats | The mapping stores the decimal separator, so `1.250,50` and `1 250,50` both read. Grouping is strict: a number in the other convention is reported **unreadable**, never misread (`1.250,50` read with a point setting is not 1.25). |
| Credit notes | `(120.00)`, `-120.00`, `120.00-` and `120.00 CR` all read as negative. |
| Split lines | Lines sharing a reference are summed and compared once. The same line repeated is a **duplicate**; several lines totalling less than our amount is **partially billed**. |
| Currency only in a header | A fixed currency per supplier. Code reads `Montant HT (OMR)` itself when the model leaves it empty. |
| Meaning change | On every run, every row is compared with our net and gross amounts (0 tokens). If the saved basis stops fitting while the other fits, the run pauses for a person. |

### Security and data protection

| Risk | Control |
| --- | --- |
| Prompt injection in supplier files | Before the model: hidden Unicode characters are removed, cells are truncated to 60 characters, and cells or headers that look like instructions are replaced and listed for the reviewer. The prompt marks the data as data. After the model: it has no tools, its answer is schema-checked, it may only name columns that exist, code checks the mapping against our bookings, and a person approves. Worst case is a wrong *proposal* that is visible before anything is saved. |
| Personal data reaching the model | Values in columns like Guest Name, Email or Phone, and emails or phone numbers anywhere, are redacted before the prompt. Only 3 rows are ever sent. |
| Spreadsheet formulas in our output | Text starting with `= + @` (or `-` when not a number) gets a leading apostrophe in the result CSV, so a supplier cannot make Finance's Excel run a formula. |
| Free-tier data use | On Gemini's free tier, prompts may be used to improve Google's products. The CLI and the page warn unless `GEMINI_PAID_TIER=true`. |
| Unsafe uploads | Only `.csv` and `.xlsx`; macro workbooks refused; 10 MB and 50,000-row limits; upload names cleaned so a file cannot be written outside its folder. Excel files are read as stored values; formulas and macros never run. |
| Audit | Every approved mapping is versioned. An append-only history records who approved it, when, why the run paused, what the model proposed, which fields the person changed, and any security findings. The ledger records the prompt version of every call. |

### Evaluation

| Evaluation | What it shows |
| --- | --- |
| [At scale, on public data](docs/eval_at_scale.md) | 3,000 real bookings from the Hotel Booking Demand dataset (Antonio, de Almeida & Nunes, 2019, CC BY), spread across 12 suppliers in 6 layouts with every trap planted at a known rate. 9,532/9,532 correct over 3 seeds. Read again with deliberately wrong mappings: 0 silent matches, and the meaning check catches 746 of 751 swaps with 0 false alarms. Run with `python scripts/fetch_hotels.py` then `python scripts/eval_at_scale.py`. |
| [Live mapping test](docs/token_ledger.md) | `scripts/eval_mapping_live.py`: 12 layouts × 3 models through the production cleaning steps, including two prompt-injection attempts, guest data and a European format. |
| Considered and not used | **Valentine** and **GitTables** (schema-matching and table corpora): built for data-lake matching, not supplier statements, and far larger than useful here. **SROIE**-style receipt sets: scanned images, which this agent does not read. |

## Documents

| Document | What it covers |
| --- | --- |
| [docs/token_ledger.md](docs/token_ledger.md) | The filled ledger; which steps use a model and why; the one saving (58%); the model comparison; the 50-supplier estimate; the three discussion questions |
| [docs/decision_log.md](docs/decision_log.md) | The five main decisions with the option rejected, the two I'm least sure about, and the decisions behind the additions |
| [docs/test_results.md](docs/test_results.md) | All 27 test cases, expected vs actual |
| [docs/eval_at_scale.md](docs/eval_at_scale.md) | The at-scale evaluation on public booking data |
| [docs/mission2_voice_agent.md](docs/mission2_voice_agent.md) | One-page sketch: the voice agent |
| [docs/mission3_whatsapp_bridge.md](docs/mission3_whatsapp_bridge.md) | One-page sketch: the WhatsApp to Slack bridge |

## Repository map

| Path | Purpose |
| --- | --- |
| `recon/normalise.py` | References, amounts (formats, credit notes) and currencies |
| `recon/loaders.py` | CSV and Excel, all cells read as text, with size, row and type limits |
| `recon/mapping.py` | The saved mapping, header fingerprint, layout-change detection, audit history |
| `recon/reconcile.py` | Grouping lines per booking, matching, statuses, the period filter |
| `recon/validate.py` | 0-token checks on every proposal, and the meaning-change check |
| `recon/security.py` | Injection scan, cell cleaning, personal-data redaction, spreadsheet-safe output |
| `recon/llm.py`, `recon/proposal.py` | The only place a model is called; turning its answer into a mapping |
| `recon/agent.py` | The LangGraph flow |
| `recon/ledger.py`, `recon/prices.py` | Token ledger and model prices |
| `app.py`, `recon/cli.py` | The page and the command line |
| `recon/cases.py`, `recon/case_runner.py` | The 27-case test set |
| `recon/scale_eval.py` | The at-scale evaluation |
| `scripts/` | Dummy data, reports, token measurements, live model comparison, dataset download |
| `tests/` | 103 pytest tests, including the page run headless (fake model; no key needed) |

## What I cut, and why

| Cut | Why |
| --- | --- |
| PDF statements | The brief's flow expects CSV. PDF tables need their own extraction and testing. The loader interface is ready for a `pdfplumber` loader. |
| Approvals across sessions | The approval pause uses LangGraph's in-memory checkpointer, so approval happens in the same session. A SQLite or Postgres checkpointer would let someone approve later. |
| Roles and sign-in for approvers | The approver's name is recorded but not verified. The page is for local use only; in production it would sit behind Wego's single sign-on, with approval limited to Finance roles. |
| A second approver for changes | One person approves today. For a supplier with large volumes, a mapping change could require two people. |
| Checking the statement's own total line | The TOTAL line is reported as unreadable. It could instead be checked against the sum of the lines. |
| Meaning changes other than net/gross | The meaning check covers net/gross only. A supplier silently switching currency under the same header would show as currency mismatches, not as a paused run. |

## Use of AI coding tools

> **[Your own words here: where you used AI tools, and what you reviewed, ran and changed yourself.]**

## Time spent

> **[Your honest total, and the split by part: the core brief, then the additions beyond it.]**
