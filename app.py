"""Streamlit page for the reconciliation agent.

    streamlit run app.py

The page drives the same LangGraph agent as the command line, so model use,
checks and the token ledger are identical. It replaces the terminal prompt
with a form a Finance colleague can use, and adds the audit trail of every
approved mapping.
"""

import os
import re
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from langgraph.types import Command

from recon import ledger
from recon.agent import INTERNAL_FILE, OUTPUT_DIR, build_agent, new_run
from recon.loaders import MAX_BYTES, load_internal_bookings, load_statement
from recon.mapping import MAPPINGS_DIR, Mapping, clean_header, read_history
from recon.normalise import KNOWN_CURRENCIES, parse_amount
from recon.validate import BLOCK_PREFIX, validate

ROOT = Path(__file__).resolve().parent
STATEMENTS = ROOT / "data" / "statements"

load_dotenv(ROOT / ".env")
st.set_page_config(page_title="Supplier reconciliation", layout="wide")

TITLES = {
    "onboard": "New supplier: check the proposed column mapping",
    "meaning changed": "Meaning changed: same columns, but the amounts no longer fit the saved mapping",
}


# --- helpers ---------------------------------------------------------------------
def model_client():
    """The real Gemini client, or a client placed in the session (used by the tests)."""
    if "model_client" not in st.session_state:
        from recon.llm import GeminiClient
        st.session_state.model_client = GeminiClient()
    return st.session_state.model_client


def paths() -> dict:
    """Folders for mappings, ledger and results. Tests put temporary folders in the session."""
    return st.session_state.get("paths", {})


def ledger_rows() -> list[dict]:
    return ledger.read(paths().get("ledger_path", ledger.LEDGER_PATH))


def samples(statement: pd.DataFrame, column: str | None) -> str:
    if not column:
        return "-"
    for col in statement.columns:
        if clean_header(col) == clean_header(column):
            return " | ".join(statement[col].head(3).astype(str))
    return "(not in file)"


def safe_name(name: str) -> str:
    """Only the file name, only ordinary characters: an upload can never write outside its folder."""
    stem = re.sub(r"[^\w.-]", "_", Path(name).name)[:80]
    return stem.lstrip(".") or "upload.csv"


def statement_path(choice: str, upload) -> Path | None:
    if upload is not None:
        if upload.size > MAX_BYTES:
            raise ValueError(f"the file is over {MAX_BYTES // (1024 * 1024)} MB")
        uploads = paths().get("output_dir", OUTPUT_DIR) / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        path = uploads / safe_name(upload.name)
        path.write_bytes(upload.getvalue())
        return path
    return STATEMENTS / choice if choice else None


def start_run(supplier: str, path: Path, period: str | None) -> None:
    agent = build_agent(model_client(), **paths())
    state, config = new_run(supplier, str(path), period=period)
    st.session_state.update(agent=agent, config=config, run_id=state["run_id"],
                            file=str(path), result=agent.invoke(state, config))


def resume(decision: dict) -> None:
    agent, config = st.session_state.agent, st.session_state.config
    st.session_state.result = agent.invoke(Command(resume=decision), config)


# --- sidebar: choose a statement ---------------------------------------------------
internal = load_internal_bookings(INTERNAL_FILE)
suppliers = sorted(internal["supplier"].unique())
files = sorted(p.name for p in STATEMENTS.glob("*") if p.suffix.lower() in (".csv", ".xlsx"))
months = internal["check_in"].str[:7].value_counts()
NO_PERIOD = "(all bookings)"

with st.sidebar:
    st.header("Reconcile a statement")
    supplier = st.selectbox("Supplier", suppliers, key="supplier")
    choice = st.selectbox("Sample statement", files, key="file_choice")
    upload = st.file_uploader("…or upload a CSV or Excel file", type=["csv", "xlsx"])
    period_options = [NO_PERIOD] + sorted(months.index)
    period = st.selectbox("Statement period", period_options, key="period",
                          index=period_options.index(months.index[0]),
                          help="Only bookings with a check-in in this month can be reported as missing.")
    if st.button("Run", type="primary", key="run", width="stretch"):
        try:
            start_run(supplier, statement_path(choice, upload), None if period == NO_PERIOD else period)
        except Exception as exc:  # shown on the page, never swallowed
            st.session_state.result = None
            st.error(f"Could not run: {exc}")
    st.caption("A new supplier, a changed layout, or amounts that changed meaning pause for your "
               "approval. A repeat run with nothing changed makes no model calls.")
    if os.environ.get("GEMINI_PAID_TIER", "false").lower() != "true":
        st.warning("Free tier: Google may use prompts to improve its products. Use demo data only, "
                   "or set GEMINI_PAID_TIER=true with a paid key.")

tab_run, tab_ledger, tab_history = st.tabs(["Run", "Token ledger", "Mapping history"])

# --- main: approval or result ------------------------------------------------------
with tab_run:
    result = st.session_state.get("result")
    if not result:
        st.info("Choose a supplier, a statement and a period, then press Run.")

    elif "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        statement = load_statement(st.session_state.file)
        headers = list(statement.columns)
        proposal = payload["proposal"]
        run_key = st.session_state.run_id  # fresh widget keys for every run

        st.subheader(TITLES.get(payload["reason"], f"Layout changed: {', '.join(payload['missing'])} is missing"))
        if payload["reason"] == "meaning changed":
            st.warning(f"Why this run paused: {payload['model_note']}. No model was used: the evidence "
                       "is our own bookings. The proposal below switches the amount basis.")
        elif payload["reason"] != "onboard":
            st.caption("The model was asked about the changed column only. Check the replacement below.")
        elif payload.get("model_note"):
            st.caption(f"Model note: {payload['model_note']}")
        if payload.get("security"):
            st.warning("Security: this text was removed or redacted before any model call. "
                       "Check the file before approving.\n\n" + "\n".join(f"- {s}" for s in payload["security"]))

        def pick(label: str, current: str | None, key: str):
            index = headers.index(current) if current in headers else 0
            return st.selectbox(label, headers, index=index, key=key)

        left, right = st.columns(2)
        with left:
            ref = pick("Booking reference column", proposal["ref_column"], f"{run_key}_ref")
            st.caption(f"Sample: {samples(statement, ref)}")
            amount = pick("Amount column", proposal["amount_column"], f"{run_key}_amount")
            st.caption(f"Sample: {samples(statement, amount)}")
            sources = ["a column", "inside the amount", "a fixed currency"]
            current_source = ("a column" if proposal["currency_column"] else
                              "a fixed currency" if proposal.get("fixed_currency") else "inside the amount")
            source = st.radio("Currency comes from", sources, index=sources.index(current_source),
                              key=f"{run_key}_cursource", horizontal=True)
            currency = fixed = None
            if source == "a column":
                currency = pick("Currency column", proposal["currency_column"], f"{run_key}_currency")
                st.caption(f"Sample: {samples(statement, currency)}")
            elif source == "a fixed currency":
                codes = sorted(KNOWN_CURRENCIES)
                fixed = st.selectbox("Currency for every row", codes, key=f"{run_key}_fixed",
                                     index=codes.index(proposal["fixed_currency"])
                                     if proposal.get("fixed_currency") in codes else 0)
            else:
                found = [parse_amount(v, proposal.get("decimal_separator", "."))[1] or "?"
                         for v in statement[amount].head(3)]
                st.caption(f"Read from the amount: {' | '.join(found)}")
        with right:
            basis = st.radio("Amounts are", ["net", "gross"], key=f"{run_key}_basis", horizontal=True,
                             index=0 if proposal["amount_basis"] == "net" else 1,
                             format_func=lambda b: "net (before tax)" if b == "net" else "gross (including tax)")
            decimal = st.radio("Decimal separator", [".", ","], key=f"{run_key}_decimal", horizontal=True,
                               index=0 if proposal.get("decimal_separator", ".") == "." else 1,
                               format_func=lambda d: "point (1,250.50)" if d == "." else "comma (1.250,50)")
            approver = st.text_input("Approved by", key=f"{run_key}_approver")

        edited = {**proposal, "ref_column": ref, "amount_column": amount, "currency_column": currency,
                  "currency_in_amount": source == "inside the amount", "fixed_currency": fixed,
                  "amount_basis": basis, "decimal_separator": decimal,
                  "ignored_columns": [h for h in headers if h not in (ref, amount, currency)]}
        warnings = validate(Mapping(**edited), statement, internal)
        blocked = any(w.startswith(BLOCK_PREFIX) for w in warnings)
        if warnings:
            st.error("Checks failed:\n\n" + "\n".join(f"- {w}" for w in warnings))
        else:
            st.success("Checks passed: the columns exist, the sample rows can be read, "
                       "and the sample amounts agree with our bookings.")

        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve and reconcile", type="primary", key=f"{run_key}_approve",
                              disabled=blocked or not approver.strip(), width="stretch"):
            changes = {k: v for k, v in edited.items() if v != proposal.get(k)}
            resume({"action": "approve", "edits": changes, "approver": approver.strip()})
            st.rerun()
        if reject_col.button("Reject", key=f"{run_key}_reject", width="stretch"):
            resume({"action": "reject"})
            st.rerun()
        if blocked:
            st.caption("Approval is blocked: change the reference column, or reject.")
        elif not approver.strip():
            st.caption("Enter your name to approve.")

    else:
        status = result.get("status", "unknown")
        if status == "reconciled":
            st.success(f"Reconciled: {Path(st.session_state.file).name}")
        else:
            st.warning(result.get("message", status))

        if result.get("summary"):
            summary = result["summary"]
            cols = st.columns(len(summary))
            for col, (name, count) in zip(cols, summary.items()):
                col.metric(name.replace("_", " "), count)
            for w in result.get("warnings", []):
                st.info(f"Note: {w}")
            for s in result.get("security", []):
                st.warning(f"Security: {s}")

            report = pd.read_csv(result["report"], dtype=str, keep_default_na=False)
            problems = report[report["status"] != "matched"]
            st.markdown("**Lines that need attention**")
            st.dataframe(problems, hide_index=True, width="stretch")
            st.download_button("Download full result (CSV)", report.to_csv(index=False),
                               file_name=Path(result["report"]).name, mime="text/csv")

        run_rows = [r for r in ledger_rows() if r["run_id"] == st.session_state.run_id]
        calls = sum(1 for r in run_rows if r["model"] != "none")
        tokens = sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in run_rows)
        st.caption(f"Model calls this run: {calls} · tokens: {tokens}")

# --- token ledger -----------------------------------------------------------------
with tab_ledger:
    rows = ledger_rows()
    if not rows:
        st.info("No runs yet.")
    else:
        df = pd.DataFrame(rows)
        for c in ("input_tokens", "output_tokens"):
            df[c] = df[c].astype(int)
        total = int(df["input_tokens"].sum() + df["output_tokens"].sum())
        a, b, c = st.columns(3)
        a.metric("Tokens used", f"{total:,}", help=f"Budget for the demo: {ledger.BUDGET_TOKENS:,}")
        b.metric("Model calls", int((df["model"] != "none").sum()))
        c.metric("Cost, USD (paid tier)", f"{df['cost_usd'].astype(float).sum():.6f}")
        st.progress(min(total / ledger.BUDGET_TOKENS, 1.0),
                    text=f"{total:,} of {ledger.BUDGET_TOKENS:,} tokens")
        st.dataframe(df[["timestamp", "step", "supplier", "file", "model", "input_tokens",
                         "output_tokens", "cost_usd", "prompt_version", "why"]], hide_index=True, width="stretch")

# --- mapping history (audit trail) -------------------------------------------------
with tab_history:
    st.caption("Every approved mapping version: who approved it, when, why the run paused, "
               "what the model proposed and which fields the person changed.")
    history_supplier = st.selectbox("Supplier", suppliers, key="history_supplier")
    entries = read_history(history_supplier, paths().get("mappings_dir", MAPPINGS_DIR))
    if not entries:
        st.info("No approved mappings yet for this supplier.")
    else:
        st.dataframe(pd.DataFrame([{
            "version": e["version"], "approved_at": e["approved_at"], "approved_by": e["approved_by"],
            "reason": e["reason"], "file": e["file"], "model": e["model"],
            "fields changed by the person": ", ".join(e["edited_fields"]) or "-",
            "amount basis": e["approved"]["amount_basis"], "security findings": len(e["security_findings"]),
        } for e in reversed(entries)]), hide_index=True, width="stretch")
