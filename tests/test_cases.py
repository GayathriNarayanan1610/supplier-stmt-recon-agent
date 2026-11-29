"""The brief's test set, as pytest. Same cases as scripts/eval_report.py."""

import pytest

from recon.agent import INTERNAL_FILE
from recon.case_runner import run_layout_case, run_row_case
from recon.cases import LAYOUT_CASES, ROW_CASES
from recon.loaders import load_internal_bookings


@pytest.mark.parametrize("case", ROW_CASES, ids=lambda c: c.id)
def test_row_case(case):
    outcome = run_row_case(case, load_internal_bookings(INTERNAL_FILE))
    assert outcome.passed, f"{case.description}: expected {outcome.expected}, got {outcome.actual}"


@pytest.mark.parametrize("case", LAYOUT_CASES, ids=lambda c: c.id)
def test_layout_case(case):
    outcome = run_layout_case(case)
    assert outcome.passed, f"{case.description}: expected {outcome.expected}, got {outcome.actual}"
