"""Deterministic reconciliation. No model calls.

Matches on booking reference, amount and currency, as the brief requires.
Lines with the same reference are grouped first, so split billing and credit
notes are compared as one total, and every booking gets exactly one status.
"""

from dataclasses import asdict, dataclass
from decimal import Decimal

import pandas as pd

from recon.mapping import Mapping, clean_header
from recon.normalise import normalise_currency, normalise_ref, parse_amount
from recon.security import csv_safe

TOLERANCE = Decimal("0.01")

MATCHED = "matched"
AMOUNT_MISMATCH = "amount_mismatch"
PARTIALLY_BILLED = "partially_billed"        # several lines whose total is below our amount
CURRENCY_MISMATCH = "currency_mismatch"
DUPLICATE_ON_STATEMENT = "duplicate_on_statement"
MISSING_IN_INTERNAL = "missing_in_internal"    # supplier billed it, we have no booking
MISSING_ON_STATEMENT = "missing_on_statement"  # we have a booking in this period, supplier did not bill it
UNREADABLE_ROW = "unreadable_row"              # e.g. a "TOTAL" line or a blank amount


@dataclass
class ResultRow:
    booking_ref: str
    status: str
    statement_amount: str = ""
    internal_amount: str = ""
    statement_currency: str = ""
    internal_currency: str = ""
    difference: str = ""
    lines: int = 0
    note: str = ""


@dataclass
class Line:
    number: int
    amount: Decimal
    currency: str


def _column(df: pd.DataFrame, wanted: str) -> str:
    """Find the real column name, ignoring case and spacing."""
    for col in df.columns:
        if clean_header(col) == clean_header(wanted):
            return col
    raise KeyError(wanted)


def in_period(check_in: str, period: str | None) -> bool:
    """period is 'YYYY-MM'; check_in is an ISO date. No period means every booking counts."""
    return period is None or str(check_in).startswith(period)


def _read_lines(statement: pd.DataFrame, mapping: Mapping) -> tuple[dict[str, list[Line]], list[ResultRow]]:
    ref_col = _column(statement, mapping.ref_column)
    amount_col = _column(statement, mapping.amount_column)
    currency_col = _column(statement, mapping.currency_column) if mapping.currency_column else None
    fixed = normalise_currency(mapping.fixed_currency) if mapping.fixed_currency else None

    groups: dict[str, list[Line]] = {}
    unreadable: list[ResultRow] = []
    for i, row in statement.iterrows():
        raw_ref = row[ref_col]
        ref = normalise_ref(raw_ref)
        amount, currency_in_cell = parse_amount(row[amount_col], mapping.decimal_separator)
        if currency_col:
            currency = normalise_currency(row[currency_col])
        else:
            currency = currency_in_cell or fixed

        if ref is None or amount is None or currency is None:
            if ref is None:
                reason = "not a booking reference (for example a totals line)"
            elif amount is None:
                reason = "amount could not be read"
            else:
                reason = "currency missing or not recognised"
            unreadable.append(ResultRow(booking_ref=str(raw_ref), status=UNREADABLE_ROW,
                                        statement_amount=str(row[amount_col]), lines=1,
                                        note=f"statement line {i + 1}: {reason}"))
            continue
        groups.setdefault(ref, []).append(Line(i + 1, amount, currency))
    return groups, unreadable


def _compare(ref: str, lines: list[Line], booking, internal_amount_col: str) -> ResultRow:
    total = sum((l.amount for l in lines), Decimal("0.00"))
    currencies = sorted({l.currency for l in lines})
    line_numbers = ", ".join(str(l.number) for l in lines)
    many = len(lines) > 1

    if booking is None:
        return ResultRow(ref, MISSING_IN_INTERNAL, str(total), statement_currency="/".join(currencies),
                         lines=len(lines), note="supplier billed a booking we have no record of")

    our_amount, _ = parse_amount(booking[internal_amount_col])
    our_currency = normalise_currency(booking["currency"])
    base = dict(booking_ref=ref, statement_amount=str(total), internal_amount=str(our_amount),
                statement_currency="/".join(currencies), internal_currency=our_currency, lines=len(lines))

    if currencies != [our_currency]:
        note = "lines in more than one currency" if len(currencies) > 1 else ""
        return ResultRow(status=CURRENCY_MISMATCH, note=note, **base)

    amounts = [l.amount for l in lines]
    if many and len(set(amounts)) == 1 and abs(amounts[0] - our_amount) <= TOLERANCE:
        return ResultRow(status=DUPLICATE_ON_STATEMENT, difference=str(total - our_amount),
                         note=f"the same line appears {len(lines)} times (lines {line_numbers})", **base)

    difference = total - our_amount
    credits = sum(1 for a in amounts if a < 0)
    detail = f"{len(lines)} lines ({line_numbers})" + (f", {credits} credit note(s)" if credits else "")
    if abs(difference) <= TOLERANCE:
        return ResultRow(status=MATCHED, note=detail if many else "", **base)
    if many and difference < 0:
        return ResultRow(status=PARTIALLY_BILLED, difference=str(difference),
                         note=f"billed {total} of {our_amount} across {detail}", **base)
    return ResultRow(status=AMOUNT_MISMATCH, difference=str(difference), note=detail if many else "", **base)


def reconcile(statement: pd.DataFrame, mapping: Mapping, internal: pd.DataFrame,
              period: str | None = None) -> list[ResultRow]:
    internal_amount_col = "net_amount" if mapping.amount_basis == "net" else "gross_amount"
    ours = internal[internal["supplier"] == mapping.supplier]
    bookings = {normalise_ref(r["booking_ref"]): r for _, r in ours.iterrows()}

    groups, results = _read_lines(statement, mapping)
    results = [_compare(ref, lines, bookings.get(ref), internal_amount_col) for ref, lines in groups.items()] + results

    for ref, booking in bookings.items():
        if ref not in groups and in_period(booking.get("check_in", ""), period):
            our_amount, _ = parse_amount(booking[internal_amount_col])
            results.append(ResultRow(ref, MISSING_ON_STATEMENT, internal_amount=str(our_amount),
                                     internal_currency=normalise_currency(booking["currency"]),
                                     note="we have a booking in this period the supplier did not bill"
                                     if period else "we have a booking the supplier did not bill"))
    return results


def summarise(results: list[ResultRow]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    return counts


def to_dataframe(results: list[ResultRow]) -> pd.DataFrame:
    """Every text cell is made safe for spreadsheets before it is written to a file."""
    return pd.DataFrame([{k: csv_safe(v) for k, v in asdict(r).items()} for r in results])
