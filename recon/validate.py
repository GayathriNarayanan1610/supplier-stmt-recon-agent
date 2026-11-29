"""Check a mapping with plain code. No model calls.

Used twice:
  * before a person approves a proposal (onboarding or layout fix)
  * on every repeat run, to notice that the *meaning* of a column changed
    even though the headers did not (the "basis drift" check)
"""

from dataclasses import dataclass

import pandas as pd

from recon.mapping import Mapping, clean_header
from recon.normalise import (guess_decimal_separator, normalise_currency, normalise_ref,
                             parse_amount)

CHECK_ROWS = 10  # read locally, never sent to the model


def find_column(df: pd.DataFrame, name: str | None) -> str | None:
    if not name:
        return None
    for col in df.columns:
        if clean_header(col) == clean_header(name):
            return col
    return None


@dataclass
class BasisEvidence:
    compared: int       # sample rows we could compare with our bookings
    net: int            # of those, how many equal our net amount
    gross: int          # ... and our gross amount

    def hits(self, basis: str) -> int:
        return self.net if basis == "net" else self.gross


def basis_evidence(mapping: Mapping, statement: pd.DataFrame, internal: pd.DataFrame,
                   rows: int = CHECK_ROWS) -> BasisEvidence:
    """Compare sample statement amounts with our own net and gross amounts. Zero tokens."""
    ref_col, amount_col = find_column(statement, mapping.ref_column), find_column(statement, mapping.amount_column)
    if not ref_col or not amount_col:
        return BasisEvidence(0, 0, 0)
    ours = internal[internal["supplier"] == mapping.supplier]
    by_ref = {normalise_ref(r["booking_ref"]): r for _, r in ours.iterrows()}
    evidence = BasisEvidence(0, 0, 0)
    for _, row in statement.head(rows).iterrows():
        booking = by_ref.get(normalise_ref(row[ref_col]))
        amount, _ = parse_amount(row[amount_col], mapping.decimal_separator)
        if booking is None or amount is None:
            continue
        evidence.compared += 1
        for basis, column in (("net", "net_amount"), ("gross", "gross_amount")):
            ours_amount, _ = parse_amount(booking[column])
            if ours_amount is not None and abs(ours_amount - amount) <= 0.01:
                setattr(evidence, basis, getattr(evidence, basis) + 1)
    return evidence


def basis_drift(mapping: Mapping, statement: pd.DataFrame, internal: pd.DataFrame) -> str | None:
    """On a repeat run: has the saved basis stopped fitting, while the other one fits?

    Checks every row (it costs no tokens). Needs at least 5 rows that are in our bookings;
    flags when at least 3 rows and 30% match the other basis while 10% or fewer match the saved one.
    Returns a reason, or None if nothing changed.
    """
    ev = basis_evidence(mapping, statement, internal, rows=len(statement))   # plain code: check every row
    other = "gross" if mapping.amount_basis == "net" else "net"
    saved_hits, other_hits = ev.hits(mapping.amount_basis), ev.hits(other)
    # Contrast, not a fixed share: split lines and credit notes match neither basis, so after a
    # real switch few rows fit the saved basis while a clear group fits the other one.
    if ev.compared >= 5 and other_hits >= max(3, 0.3 * ev.compared) and saved_hits <= 0.1 * ev.compared:
        return (f"the saved mapping reads amounts as {mapping.amount_basis}, but {ev.hits(other)}/{ev.compared} "
                f"sample rows now match our {other} amounts and {ev.hits(mapping.amount_basis)}/{ev.compared} "
                f"match {mapping.amount_basis}")
    return None


def validate(mapping: Mapping, statement: pd.DataFrame, internal: pd.DataFrame) -> list[str]:
    """Return human-readable warnings. An empty list means every check passed."""
    warnings: list[str] = []

    ref_col = find_column(statement, mapping.ref_column)
    amount_col = find_column(statement, mapping.amount_column)
    currency_col = find_column(statement, mapping.currency_column)

    for role, name, found in [("reference", mapping.ref_column, ref_col),
                              ("amount", mapping.amount_column, amount_col)]:
        if not found:
            warnings.append(f"{role} column '{name}' is not in the file")
    if mapping.currency_column and not currency_col:
        warnings.append(f"currency column '{mapping.currency_column}' is not in the file")
    if mapping.fixed_currency and not normalise_currency(mapping.fixed_currency):
        warnings.append(f"fixed currency '{mapping.fixed_currency}' is not a known currency code")
    if not mapping.currency_column and not mapping.currency_in_amount and not mapping.fixed_currency:
        warnings.append("no currency source: choose a currency column, 'inside the amount', or a fixed currency")
    if warnings:
        return warnings

    sample = statement.head(CHECK_ROWS)
    n = len(sample)
    refs = [normalise_ref(v) for v in sample[ref_col]]
    amounts = [parse_amount(v, mapping.decimal_separator) for v in sample[amount_col]]

    readable_refs = sum(r is not None for r in refs)
    if readable_refs < n:
        warnings.append(f"only {readable_refs}/{n} sample references look like booking references")

    readable_amounts = sum(a is not None for a, _ in amounts)
    if readable_amounts < n:
        warnings.append(f"only {readable_amounts}/{n} sample amounts could be read "
                        f"with decimal separator '{mapping.decimal_separator}'")
    guessed = guess_decimal_separator(sample[amount_col].astype(str).tolist())
    if guessed and guessed != mapping.decimal_separator:
        warnings.append(f"sample amounts look like they use '{guessed}' as the decimal separator, "
                        f"not '{mapping.decimal_separator}'")

    if currency_col:
        currencies = [normalise_currency(v) for v in sample[currency_col]]
    elif mapping.fixed_currency:
        currencies = [normalise_currency(mapping.fixed_currency)] * n
    else:
        currencies = [c for _, c in amounts]
    readable_currencies = sum(c is not None for c in currencies)
    if readable_currencies < n:
        warnings.append(f"only {readable_currencies}/{n} sample currencies could be read")

    ev = basis_evidence(mapping, statement, internal)
    if ev.compared == 0:
        warnings.append(f"none of the sample references are in our bookings for '{mapping.supplier}'")
    else:
        chosen = mapping.amount_basis
        other = "gross" if chosen == "net" else "net"
        if ev.hits(other) > ev.hits(chosen):
            warnings.append(
                f"amount_basis is '{chosen}' but {ev.hits(other)}/{ev.compared} sample rows match our "
                f"{other} amounts and only {ev.hits(chosen)}/{ev.compared} match {chosen}"
            )
    return warnings
