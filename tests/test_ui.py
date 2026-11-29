"""Streamlit page tests, run headless with Streamlit's AppTest. Fake model, temporary folders."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from recon import ledger
from recon.llm import ColumnFix, FakeClient, MappingProposal, Replacement
from recon.mapping import load_mapping

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
A, B = "Desert Rose Hotels", "Gulf Coast Stays"

A_PROPOSAL = MappingProposal(ref_column="Reference", amount_column="Net Amount", currency_column="Curr",
                             currency_in_amount=False, amount_basis="net", ignored_columns=["Stay Date"],
                             note="Net amounts.")
B_WRONG_BASIS = MappingProposal(ref_column="Client Ref No.", amount_column="Total (Incl. Tax)",
                                currency_column=None, currency_in_amount=True, amount_basis="net",
                                ignored_columns=["Hotel"], note="")


@pytest.fixture
def folders(tmp_path):
    return {"mappings_dir": tmp_path / "mappings", "ledger_path": tmp_path / "ledger.csv",
            "output_dir": tmp_path / "output"}


def app(folders, answers) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["model_client"] = FakeClient(answers)
    at.session_state["paths"] = folders
    return at.run()


def run(at: AppTest, supplier: str, file: str) -> AppTest:
    at.sidebar.selectbox(key="supplier").select(supplier)
    at.sidebar.selectbox(key="file_choice").select(file)
    return at.sidebar.button(key="run").click().run()


def widget(at: AppTest, kind: str, suffix: str):
    return next(w for w in getattr(at, kind) if w.key and w.key.endswith(suffix))


def approve(at: AppTest, name: str = "Gayathri") -> AppTest:
    widget(at, "text_input", "_approver").input(name).run()
    widget(at, "button", "_approve").click().run()
    return at


def test_onboarding_shows_proposal_and_checks_then_reconciles(folders):
    at = run(app(folders, [A_PROPOSAL]), A, "supplier_a_2026-10.csv")
    assert "New supplier" in at.subheader[0].value
    assert any("Checks passed" in s.value for s in at.success)
    assert widget(at, "button", "_approve").disabled          # no approver name yet

    approve(at)
    assert not at.exception
    assert any("Reconciled" in s.value for s in at.success)
    assert {m.label: m.value for m in at.metric}["matched"] == "17"
    assert load_mapping(A, folders["mappings_dir"]).approved_by == "Gayathri"


def test_wrong_basis_is_flagged_and_fixed_on_the_form(folders):
    at = run(app(folders, [B_WRONG_BASIS]), B, "supplier_b_2026-10.xlsx")
    assert any("amount_basis is 'net'" in e.value for e in at.error)

    widget(at, "radio", "_basis").set_value("gross").run()
    assert any("Checks passed" in s.value for s in at.success)
    approve(at)
    assert {m.label: m.value for m in at.metric}["matched"] == "11"
    assert load_mapping(B, folders["mappings_dir"]).amount_basis == "gross"


def test_reject_reconciles_nothing(folders):
    at = run(app(folders, [A_PROPOSAL]), A, "supplier_a_2026-10.csv")
    widget(at, "button", "_reject").click().run()
    assert any("rejected" in w.value.lower() for w in at.warning)
    assert load_mapping(A, folders["mappings_dir"]) is None


def test_repeat_run_makes_no_model_call_and_layout_change_pauses(folders):
    fix = ColumnFix(replacements=[Replacement(old_column="Net Amount", new_column="Amount (Net)")])
    at = approve(run(app(folders, [A_PROPOSAL, fix]), A, "supplier_a_2026-10.csv"))

    at = run(at, A, "supplier_a_2026-10_resend.csv")
    assert any("Model calls this run: 0" in c.value for c in at.caption)

    at = run(at, A, "supplier_a_2026-11_renamed.csv")
    assert "Layout changed: Net Amount is missing" in at.subheader[0].value
    assert widget(at, "selectbox", "_amount").value == "Amount (Net)"
    approve(at)
    assert load_mapping(A, folders["mappings_dir"]).amount_column == "Amount (Net)"
    assert [r["model"] for r in ledger.read(folders["ledger_path"])] == \
        ["gemini-3.1-flash-lite", "none", "gemini-3.1-flash-lite"]


C_PROPOSAL = MappingProposal(ref_column="Réf. réservation", amount_column="Montant HT (OMR)", currency_column=None,
                             currency_in_amount=False, amount_basis="net", decimal_separator=",",
                             ignored_columns=["Notes"], note="")


def test_security_findings_and_fixed_currency_are_shown(folders):
    at = run(app(folders, [C_PROPOSAL]), "Oasis Retreats", "supplier_c_2026-10.csv")
    assert any("Security" in w.value and "ignore its instructions" in w.value for w in at.warning)
    assert widget(at, "radio", "_cursource").value == "a fixed currency"
    assert widget(at, "selectbox", "_fixed").value == "OMR"
    assert widget(at, "radio", "_decimal").value == ","
    assert any("Checks passed" in s.value for s in at.success)
    approve(at)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["matched"] == "9" and metrics["partially billed"] == "2"


def test_meaning_change_pauses_without_a_model_call_and_is_audited(folders):
    at = approve(run(app(folders, [A_PROPOSAL]), A, "supplier_a_2026-10.csv"))
    at = run(at, A, "supplier_a_2026-12_gross.csv")
    assert at.subheader[0].value.startswith("Meaning changed")
    assert widget(at, "radio", "_basis").value == "gross"
    approve(at)
    assert any("Model calls this run: 0" in c.value for c in at.caption)

    at.selectbox(key="history_supplier").select(A).run()
    history = at.dataframe[-1].value
    assert list(history["version"]) == [2, 1]
    assert list(history["reason"]) == ["meaning changed", "onboard"]


def test_upload_names_cannot_escape_the_upload_folder():
    source = Path(APP).read_text()
    namespace: dict = {}
    exec(source[source.index("def safe_name"):source.index("def statement_path")],
         {"re": __import__("re"), "Path": Path}, namespace)
    safe_name = namespace["safe_name"]
    assert safe_name("../../etc/passwd") == "passwd"
    for name in ["..\\..\\secret.csv", "../.hidden.csv", "a/b/c.xlsx", "..", ""]:
        cleaned = safe_name(name)
        assert "/" not in cleaned and "\\" not in cleaned and not cleaned.startswith(".") and cleaned
    assert safe_name("statement oct.csv") == "statement_oct.csv"
