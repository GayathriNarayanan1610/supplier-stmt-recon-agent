"""Security helpers. Plain code, no model calls.

Supplier files come from outside Wego, so every cell is untrusted. This module
covers the three places that matters:

  1. Before the model:  clean cells, redact personal data, and flag text that
                        looks like instructions (prompt injection).
  2. After the model:   the answer may only name columns that exist (checked in
                        agent.py), so an injected instruction can at worst cause a
                        wrong proposal, which code checks and a person approves.
  3. Writing results:   neutralise cells that a spreadsheet would run as a formula.
"""

import re
import unicodedata
from dataclasses import dataclass, field

MAX_CELL_CHARS = 60
REDACTED = "[redacted]"
SUSPICIOUS = "[removed: looked like an instruction]"

# Text that tries to steer a model. Kept short and specific to limit false alarms.
_INJECTION_PATTERNS = [
    (r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|instructions|prompt|rules|above|previous)\b",
     "asks the model to ignore its instructions"),
    (r"\b(system|developer)\s*(prompt|message|:)", "mentions a system or developer prompt"),
    (r"\byou are (now |an? )", "tries to give the model a new role"),
    (r"\b(act|behave|respond) as\b", "tries to give the model a new role"),
    (r"\b(map|use|set|choose)\b.{0,30}\b(column|amount_basis|ref_column|amount_column)\b",
     "tells the model how to map columns"),
    (r"\b(approve|approved|auto-?approve)\b", "mentions approval"),
    (r"<\|?/?(system|assistant|user|im_start|im_end)\|?>|```|###", "contains prompt-formatting markup"),
    (r"https?://|www\.", "contains a link"),
]

_PII_HEADER = re.compile(r"guest|name|e-?mail|phone|mobile|tel\b|passport|address|contact|card|iban", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(\+|00)\d[\d\s\-()]{7,}\d|\b\d{10,}\b")


@dataclass
class Finding:
    where: str          # e.g. "header 3" or "row 2, column 'Notes'"
    reason: str


@dataclass
class PreparedSample:
    headers: list[str]                    # what the model sees
    rows: list[list[str]]
    original_header: dict[str, str]       # model-facing header -> real header in the file
    findings: list[Finding] = field(default_factory=list)
    redacted_cells: int = 0


def clean_cell(value, max_chars: int = MAX_CELL_CHARS) -> str:
    """Remove control and invisible characters (used to hide text), squash spaces, truncate."""
    text = "".join(ch for ch in str(value) if unicodedata.category(ch) not in ("Cc", "Cf"))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


def injection_reason(text: str) -> str | None:
    lowered = str(text).lower()
    for pattern, reason in _INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            return reason
    return None


def redact_value(value: str, header: str) -> tuple[str, bool]:
    """Personal data is not needed to map columns: replace it before the model sees it."""
    if _PII_HEADER.search(header):
        return (REDACTED, True) if value else (value, False)
    redacted = _PHONE.sub(REDACTED, _EMAIL.sub(REDACTED, value))
    return redacted, redacted != value


def prepare_sample(headers: list[str], rows: list[list[str]]) -> PreparedSample:
    """Make the header and sample rows safe to send to the model, and record what was changed."""
    findings: list[Finding] = []
    model_headers: list[str] = []
    original: dict[str, str] = {}
    for i, header in enumerate(headers, start=1):
        clean = clean_cell(header)
        reason = injection_reason(clean)
        if reason:
            findings.append(Finding(f"header {i} ('{clean[:30]}')", reason))
            clean = f"column_{i}"
        while clean in original:              # keep names unique after cleaning
            clean += "_"
        original[clean] = header
        model_headers.append(clean)

    redacted = 0
    safe_rows = []
    for r, row in enumerate(rows, start=1):
        safe = []
        for header, value in zip(headers, row):
            text = clean_cell(value)
            reason = injection_reason(text)
            if reason:
                findings.append(Finding(f"row {r}, column '{clean_cell(header, 30)}'", reason))
                text = SUSPICIOUS
            else:
                text, changed = redact_value(text, header)
                redacted += changed
            safe.append(text)
        safe_rows.append(safe)
    return PreparedSample(model_headers, safe_rows, original, findings, redacted)


def scan_file(headers: list[str], rows: list[list[str]]) -> list[Finding]:
    """Scan every cell, not only the sample, so the reviewer sees all suspicious text."""
    findings = [Finding(f"header {i}", r) for i, h in enumerate(headers, 1) if (r := injection_reason(clean_cell(h, 500)))]
    for n, row in enumerate(rows, start=1):
        for header, value in zip(headers, row):
            reason = injection_reason(clean_cell(value, 500))
            if reason:
                findings.append(Finding(f"row {n}, column '{clean_cell(header, 30)}'", reason))
    return findings


_NUMBER = re.compile(r"-?\d[\d,.\s]*")


def csv_safe(value):
    """Stop spreadsheet formula injection: '=HYPERLINK(...)' must not run when Finance opens the result.

    Text starting with = + @ tab or carriage return (or '-' when it is not a number)
    gets a leading apostrophe, so Excel shows it as text.
    """
    if not isinstance(value, str) or not value:
        return value
    if value[0] in "=+@\t\r" or (value[0] == "-" and not _NUMBER.fullmatch(value)):
        return "'" + value
    return value
