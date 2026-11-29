"""The saved, human-approved column mapping for one supplier.

A mapping is learned once (Phase 2: one model call + a person's approval),
then reused on every later run with zero model calls. The header fingerprint
lets a later run notice that the layout changed, so it stops instead of guessing.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

MAPPINGS_DIR = Path(__file__).resolve().parent.parent / "mappings"


class Mapping(BaseModel):
    supplier: str = Field(description="Supplier name exactly as in the internal bookings file")
    ref_column: str = Field(description="Statement column holding our booking reference")
    amount_column: str = Field(description="Statement column holding the amount")
    currency_column: str | None = Field(
        default=None, description="Statement column holding the currency, if there is one"
    )
    currency_in_amount: bool = Field(
        default=False, description="True when the currency is written inside the amount, e.g. 'AED 310'"
    )
    amount_basis: Literal["net", "gross"] = Field(
        description="'net' = before tax, 'gross' = including tax"
    )
    decimal_separator: Literal[".", ","] = Field(
        default=".", description="'.' for 1,250.50 or ',' for 1.250,50"
    )
    fixed_currency: str | None = Field(
        default=None, description="Currency for every row, when it appears only in a header or title"
    )
    ignored_columns: list[str] = Field(default_factory=list)
    header_fingerprint: str = ""
    approved_by: str | None = None
    approved_at: str | None = None
    version: int = 0

    def required_columns(self) -> list[str]:
        cols = [self.ref_column, self.amount_column]
        if self.currency_column:
            cols.append(self.currency_column)
        return cols


def clean_header(name: str) -> str:
    """Compare headers loosely: ' Net  Amount ' == 'net amount'."""
    return re.sub(r"\s+", " ", str(name)).strip().lower()


def fingerprint(headers: list[str]) -> str:
    """Same columns (any order, any case/spacing) -> same fingerprint."""
    cleaned = sorted(clean_header(h) for h in headers)
    return hashlib.sha256("|".join(cleaned).encode()).hexdigest()[:16]


@dataclass
class LayoutCheck:
    ok: bool
    missing: list[str] = field(default_factory=list)      # mapped columns no longer in the file
    unexpected: list[str] = field(default_factory=list)   # columns in the file we have never seen

    @property
    def blocked(self) -> bool:
        """A mapped column is gone: reconciling now could give a silent wrong result."""
        return bool(self.missing)


def check_layout(mapping: Mapping, headers: list[str]) -> LayoutCheck:
    """Decide whether a new file still fits the approved mapping.

    Fast path: identical fingerprint. Otherwise list exactly what moved,
    so the agent can stop and ask about those columns only.
    """
    if fingerprint(headers) == mapping.header_fingerprint:
        return LayoutCheck(ok=True)

    present = {clean_header(h) for h in headers}
    known = {clean_header(c) for c in mapping.required_columns() + mapping.ignored_columns}

    missing = [c for c in mapping.required_columns() if clean_header(c) not in present]
    unexpected = [h for h in headers if clean_header(h) not in known]
    return LayoutCheck(ok=not missing and not unexpected, missing=missing, unexpected=unexpected)


def supplier_slug(supplier: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", supplier.lower()).strip("_")


def save_mapping(mapping: Mapping, directory: Path = MAPPINGS_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{supplier_slug(mapping.supplier)}.json"
    path.write_text(json.dumps(mapping.model_dump(), indent=2), encoding="utf-8")
    return path


def record_history(entry: dict, supplier: str, directory: Path = MAPPINGS_DIR) -> Path:
    """Append-only audit trail: every approved version, who approved it and what changed."""
    folder = directory / "history"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{supplier_slug(supplier)}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return path


def read_history(supplier: str, directory: Path = MAPPINGS_DIR) -> list[dict]:
    path = directory / "history" / f"{supplier_slug(supplier)}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_mapping(supplier: str, directory: Path = MAPPINGS_DIR) -> Mapping | None:
    path = directory / f"{supplier_slug(supplier)}.json"
    if not path.exists():
        return None
    return Mapping.model_validate_json(path.read_text(encoding="utf-8"))
