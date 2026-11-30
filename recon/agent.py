"""The reconciliation agent as a LangGraph graph.

    load ──► (no saved mapping) ─────────────► propose_mapping ─┐
      ├──► (a mapped column is gone) ────────► propose_fix ─────┤
      ├──► (same headers, amounts changed     ► propose_basis ───┼─► review (person approves) ─► reconcile
      │     meaning: net <-> gross)                              │
      ├──► (gone, nothing new to map) ───────► stop             │
      └──► (layout and meaning unchanged) ───────────────────────────────────────────────────► reconcile

Only propose_mapping and propose_fix call a model. The meaning check
(propose_basis) is plain code comparing sample rows with our own bookings.
A repeat run with an unchanged layout and meaning makes zero model calls.

LangGraph is used for one reason: interrupt() pauses the run at "review",
keeps its state in a checkpointer, and resumes with the person's decision.
It adds no tokens.
"""

import getpass
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from recon import ledger
from recon.llm import PROMPT_VERSION, ColumnFix, MappingProposal, ModelClient, fix_prompt, mapping_prompt
from recon.loaders import load_internal_bookings, load_statement
from recon.mapping import (Mapping, check_layout, fingerprint, load_mapping, record_history,
                           save_mapping)
from recon.proposal import to_mapping
from recon.reconcile import reconcile, summarise, to_dataframe
from recon.security import prepare_sample, scan_file
from recon.validate import basis_drift, blocking_issues, validate

ROOT = Path(__file__).resolve().parent.parent
INTERNAL_FILE = ROOT / "data" / "internal_bookings.csv"
OUTPUT_DIR = ROOT / "output"


class RunState(TypedDict, total=False):
    run_id: str
    supplier: str
    file: str
    period: str | None      # "YYYY-MM": only bookings with a check-in in this month can be "missing"
    sample_rows: int
    headers: list[str]
    layout_missing: list[str]
    layout_unexpected: list[str]
    drift: str              # why the saved amount basis no longer fits, if it does not
    security: list[str]     # suspicious text found anywhere in the file
    proposal: dict          # a full Mapping as a dict, waiting for approval
    proposal_reason: str    # "onboard", "layout fix" or "meaning changed"
    model_note: str
    warnings: list[str]
    model_calls: int
    status: str             # reconciled | rejected | stopped
    message: str
    summary: dict
    report: str


def build_agent(model: ModelClient, *, mappings_dir: Path | None = None,
                ledger_path: Path | None = None, internal_file: Path = INTERNAL_FILE,
                output_dir: Path = OUTPUT_DIR):
    """Build the graph. Paths are parameters so tests can use temporary folders."""
    mapping_kwargs = {"directory": mappings_dir} if mappings_dir else {}
    ledger_kwargs = {"path": ledger_path} if ledger_path else {}
    internal = load_internal_bookings(internal_file)

    def _statement(state: RunState):
        return load_statement(state["file"])

    def _log(state: RunState, step: str, usage, why: str) -> None:
        ledger.record(run_id=state["run_id"], step=step, supplier=state["supplier"],
                      file=Path(state["file"]).name, model=model.model,
                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                      thinking_tokens=usage.thinking_tokens, why=why, prompt_version=PROMPT_VERSION,
                      **ledger_kwargs)

    # --- nodes -----------------------------------------------------------------
    def load(state: RunState) -> RunState:
        statement = _statement(state)
        headers = list(statement.columns)
        findings = scan_file(headers, statement.astype(str).values.tolist())
        update: RunState = {"headers": headers, "model_calls": 0, "warnings": [], "drift": "",
                            "security": [f"{f.where}: {f.reason}" for f in findings]}
        saved = load_mapping(state["supplier"], **mapping_kwargs)
        if saved:
            check = check_layout(saved, headers)
            update.update(layout_missing=check.missing, layout_unexpected=check.unexpected)
            if check.unexpected and not check.blocked:
                update["warnings"] = [f"new column(s) ignored: {', '.join(check.unexpected)}"]
            if not check.blocked:
                update["drift"] = basis_drift(saved, statement, internal) or ""
        return update

    def route_after_load(state: RunState) -> str:
        saved = load_mapping(state["supplier"], **mapping_kwargs)
        if saved is None:
            return "propose_mapping"
        if state.get("layout_missing"):
            return "propose_fix" if state.get("layout_unexpected") else "stop"
        if state.get("drift"):
            return "propose_basis"
        return "reconcile"

    def propose_mapping(state: RunState) -> RunState:
        statement = _statement(state)
        rows = statement.head(state["sample_rows"]).astype(str).values.tolist()
        safe = prepare_sample(state["headers"], rows)          # cleaned, redacted, injection removed
        answer, usage = model.generate(mapping_prompt(safe.headers, safe.rows), MappingProposal)
        _log(state, "onboard", usage, "first time this supplier is seen: column meaning needs judgement")

        proposal, note = to_mapping(answer, safe, state["supplier"], state["headers"])
        security = state.get("security", [])
        if safe.redacted_cells:
            security = security + [f"{safe.redacted_cells} sample cell(s) with personal data were redacted "
                                   "before the model saw them"]
        return {"proposal": proposal.model_dump(), "proposal_reason": "onboard", "model_note": note,
                "model_calls": state["model_calls"] + 1, "security": security,
                "warnings": validate(proposal, statement, internal)}

    def propose_fix(state: RunState) -> RunState:
        statement = _statement(state)
        saved = load_mapping(state["supplier"], **mapping_kwargs)
        new_columns, cleaned_to_real = {}, {}
        for i, c in enumerate(state["layout_unexpected"]):
            safe = prepare_sample([c], [[v] for v in statement[c].head(3).astype(str)])
            shown = safe.headers[0] if safe.headers[0] != "column_1" else f"new_column_{i + 1}"
            new_columns[shown] = [row[0] for row in safe.rows]
            cleaned_to_real[shown] = c
        answer, usage = model.generate(fix_prompt(state["layout_missing"], new_columns), ColumnFix)
        _log(state, "layout fix", usage, "a mapped column disappeared: only the changed columns are sent")

        unresolved = [r.old_column for r in answer.replacements
                      if not r.new_column or cleaned_to_real.get(r.new_column, r.new_column) not in state["headers"]]
        if unresolved:
            return {"model_calls": state["model_calls"] + 1, "status": "stopped",
                    "message": f"Stopped. No usable replacement found for {unresolved}. "
                               "Nothing was reconciled; a person needs to check the file."}

        updated = saved.model_dump()
        for rep in answer.replacements:
            new = cleaned_to_real.get(rep.new_column, rep.new_column)
            for role in ("ref_column", "amount_column", "currency_column"):
                if updated[role] == rep.old_column:
                    updated[role] = new
        used = {updated["ref_column"], updated["amount_column"], updated["currency_column"]}
        updated["ignored_columns"] = saved.ignored_columns + [c for c in state["layout_unexpected"] if c not in used]
        updated["header_fingerprint"] = fingerprint(state["headers"])
        updated.update(approved_by=None, approved_at=None)
        proposal = Mapping(**updated)
        replaced = [cleaned_to_real.get(r.new_column, r.new_column) for r in answer.replacements]
        return {"proposal": proposal.model_dump(), "proposal_reason": "layout fix",
                "model_note": f"changed: {state['layout_missing']} -> {replaced}",
                "model_calls": state["model_calls"] + 1, "warnings": validate(proposal, statement, internal)}

    def propose_basis(state: RunState) -> RunState:
        """Same headers, different meaning. Plain code: no model call, the evidence is our bookings."""
        saved = load_mapping(state["supplier"], **mapping_kwargs)
        flipped = "gross" if saved.amount_basis == "net" else "net"
        proposal = saved.model_copy(update={"amount_basis": flipped, "approved_by": None, "approved_at": None})
        return {"proposal": proposal.model_dump(), "proposal_reason": "meaning changed",
                "model_note": state["drift"],
                "warnings": validate(proposal, _statement(state), internal)}

    def review(state: RunState) -> RunState:
        """Pause here. The CLI or the page shows the proposal and resumes with the person's decision."""
        decision: dict[str, Any] = interrupt({
            "reason": state["proposal_reason"], "proposal": state["proposal"],
            "warnings": state["warnings"], "model_note": state.get("model_note", ""),
            "missing": state.get("layout_missing", []), "security": state.get("security", []),
        })
        if decision.get("action") != "approve":
            return {"status": "rejected", "message": "Mapping rejected. Nothing was reconciled."}

        previous = load_mapping(state["supplier"], **mapping_kwargs)
        edits = decision.get("edits", {})
        mapping = Mapping(**{**state["proposal"], **edits})
        # Last line of defence: the page and the CLI already refuse, but the agent checks again,
        # so no caller can save a mapping that another column clearly fits better.
        blockers = blocking_issues(mapping, _statement(state), internal)
        if blockers:
            return {"status": "blocked",
                    "message": "Approval refused, nothing was saved: " + " ".join(blockers)}
        mapping.approved_by = decision.get("approver") or getpass.getuser()
        mapping.approved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        mapping.version = (previous.version if previous else 0) + 1
        save_mapping(mapping, **mapping_kwargs)
        record_history({
            "version": mapping.version, "supplier": mapping.supplier, "reason": state["proposal_reason"],
            "approved_by": mapping.approved_by, "approved_at": mapping.approved_at, "file": Path(state["file"]).name,
            "model": model.model if state.get("model_calls") else "none",
            "prompt_version": PROMPT_VERSION if state.get("model_calls") else "",
            "proposed": state["proposal"], "edited_fields": sorted(edits), "approved": mapping.model_dump(),
            "security_findings": state.get("security", []),
        }, mapping.supplier, **mapping_kwargs)
        # Warnings were about the proposal; the person has now seen them and decided.
        return {"proposal": mapping.model_dump(), "warnings": []}

    def route_after_review(state: RunState) -> str:
        return END if state.get("status") in ("rejected", "blocked") else "reconcile"

    def stop(state: RunState) -> RunState:
        if state.get("model_calls", 0) == 0:
            _no_model_row(state, "stopped: mapped column missing, no new column to map it to")
        return {"status": "stopped",
                "message": f"Stopped. Column(s) {state['layout_missing']} are missing and the file has "
                           "no new column that could replace them. Nothing was reconciled."}

    def run_reconcile(state: RunState) -> RunState:
        mapping = load_mapping(state["supplier"], **mapping_kwargs)
        results = reconcile(_statement(state), mapping, internal, period=state.get("period"))
        output_dir.mkdir(parents=True, exist_ok=True)
        report = output_dir / f"{Path(state['file']).stem}_result.csv"
        to_dataframe(results).to_csv(report, index=False)
        if state.get("model_calls", 0) == 0:
            if state.get("proposal_reason") == "meaning changed":
                _no_model_row(state, "amounts changed meaning (net/gross): caught by plain code, approved by a person",
                              step="meaning check")
            else:
                _no_model_row(state, "saved mapping reused, layout unchanged")
        warnings = list(state.get("warnings", []))
        if not state.get("period"):
            warnings.append("no period given: every booking for this supplier counts as expected on the statement")
        return {"status": "reconciled", "summary": summarise(results), "report": str(report), "warnings": warnings}

    def _no_model_row(state: RunState, why: str, step: str = "repeat run") -> None:
        ledger.record(run_id=state["run_id"], step=step, supplier=state["supplier"],
                      file=Path(state["file"]).name, model="none", why=why, **ledger_kwargs)

    # --- graph -----------------------------------------------------------------
    graph = StateGraph(RunState)
    for name, node in [("load", load), ("propose_mapping", propose_mapping), ("propose_fix", propose_fix),
                       ("propose_basis", propose_basis), ("review", review), ("stop", stop),
                       ("reconcile", run_reconcile)]:
        graph.add_node(name, node)

    graph.set_entry_point("load")
    graph.add_conditional_edges("load", route_after_load,
                                ["propose_mapping", "propose_fix", "propose_basis", "stop", "reconcile"])
    graph.add_edge("propose_mapping", "review")
    graph.add_conditional_edges("propose_fix", lambda s: END if s.get("status") == "stopped" else "review",
                                ["review", END])
    graph.add_edge("propose_basis", "review")
    graph.add_conditional_edges("review", route_after_review, ["reconcile", END])
    graph.add_edge("stop", END)
    graph.add_edge("reconcile", END)
    return graph.compile(checkpointer=MemorySaver())


def new_run(supplier: str, file: str, sample_rows: int = 3, period: str | None = None) -> tuple[RunState, dict]:
    run_id = uuid.uuid4().hex[:8]
    state: RunState = {"run_id": run_id, "supplier": supplier, "file": str(file),
                       "sample_rows": sample_rows, "period": period}
    return state, {"configurable": {"thread_id": run_id}}
