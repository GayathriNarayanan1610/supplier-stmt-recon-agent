"""Plain-code normalisers. No model calls here.

Traps from the brief handled here:
  1. Reference format differs:   "bk2001" vs "BK-2001"
  2. Currency inside the amount: "AED 310"
  4. Thousands separator:        "1,250.50"
(Trap 3, net vs gross amounts, is handled by the mapping's amount_basis.)

Beyond the brief's examples:
  * European formats with a decimal comma: "1.250,50", "1 250,50"
  * Credit notes: "(120.00)", "-120.00", "120.00-", "120.00 CR"
  * Currency written only in a header, e.g. "Amount (EUR)"
"""

import re
from decimal import Decimal, InvalidOperation

# Currencies we accept. Anything else is treated as unreadable, not guessed.
KNOWN_CURRENCIES = {
    "USD", "EUR", "GBP", "AED", "SAR", "QAR", "KWD", "BHD", "OMR", "EGP", "INR",
}

_REF_PATTERN = re.compile(r"([A-Z]+)[-_/]?(\d+)")
_CURRENCY_TOKEN = re.compile(r"(?<![A-Z])([A-Z]{3})(?![A-Z])")
_CREDIT_SUFFIX = re.compile(r"\s*(CR|CREDIT)$")
_GROUPING = re.compile(r"[\s  ']")   # spaces, non-breaking spaces, Swiss apostrophe
CENT = Decimal("0.01")


def normalise_ref(raw) -> str | None:
    """Turn any booking reference spelling into one canonical form.

    "bk2001", "BK-2001", " Bk 2001 ", "bk_2001"  ->  "BK-2001"
    Returns None when the value does not look like a booking reference
    (for example a "TOTAL" row at the bottom of a statement).
    """
    if raw is None:
        return None
    text = re.sub(r"\s+", "", str(raw)).upper()
    match = _REF_PATTERN.fullmatch(text)
    if not match:
        return None
    prefix, number = match.groups()
    return f"{prefix}-{number}"


def parse_amount(raw, decimal_separator: str = ".") -> tuple[Decimal | None, str | None]:
    """Read an amount cell. Returns (amount, currency_found_in_cell).

    "1,250.50"          -> (1250.50, None)
    "AED 310"           -> (310.00, "AED")
    "1.250,50" with ",' -> (1250.50, None)
    "(120.00)", "120.00-", "-120.00", "120.00 CR"  -> (-120.00, None)
    "n/a"               -> (None, None)
    """
    if raw is None:
        return None, None
    text = str(raw).strip().upper()
    if not text:
        return None, None

    currency = None
    token = _CURRENCY_TOKEN.search(text)
    if token and token.group(1) in KNOWN_CURRENCIES:
        currency = token.group(1)
        text = (text[:token.start()] + text[token.end():]).strip()

    negative = False
    if _CREDIT_SUFFIX.search(text):
        negative, text = True, _CREDIT_SUFFIX.sub("", text)
    text = _GROUPING.sub("", text)
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text.endswith("-"):
        negative, text = True, text[:-1]
    if text.startswith("-"):
        negative, text = True, text[1:]

    # Strict grouping: thousands separators must sit every 3 digits. A number written in
    # the other convention ("1.250,50" read with ".") is reported unreadable, never misread.
    group, dec = (".", ",") if decimal_separator == "," else (",", ".")
    pattern = rf"(\d{{1,3}}(\{group}\d{{3}})+|\d+)(\{dec}\d+)?"
    if not re.fullmatch(pattern, text):
        return None, currency
    text = text.replace(group, "").replace(dec, ".")
    try:
        amount = Decimal(text).quantize(CENT)
    except InvalidOperation:
        return None, currency
    return (-amount if negative else amount), currency


def guess_decimal_separator(values: list[str]) -> str | None:
    """Look at sample amounts and say which decimal separator they use, if it is clear.

    "1.250,50" -> ","   "1,250.50" -> "."   "310" -> None (cannot tell)
    """
    votes = {".": 0, ",": 0}
    for raw in values:
        text = _GROUPING.sub("", str(raw))
        digits = re.sub(r"[^\d.,]", "", text)
        match = re.search(r"([.,])(\d{1,2})$", digits)
        if match:
            votes[match.group(1)] += 1
    if votes["."] and not votes[","]:
        return "."
    if votes[","] and not votes["."]:
        return ","
    return None


def currency_in_header(header: str) -> str | None:
    """'Amount (EUR)' -> 'EUR'; 'Total' -> None."""
    for token in _CURRENCY_TOKEN.findall(str(header).upper()):
        if token in KNOWN_CURRENCIES:
            return token
    return None


def normalise_currency(raw) -> str | None:
    """'usd ' -> 'USD'. Unknown codes return None so the row is flagged."""
    if raw is None:
        return None
    code = str(raw).strip().upper()
    return code if code in KNOWN_CURRENCIES else None
