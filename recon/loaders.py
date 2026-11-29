"""Read a statement file into a table of text cells. No model calls.

Every cell is read as text, so "1,250.50" and "bk2001" reach the normalisers
exactly as the supplier wrote them. One loader per format, same output shape,
so adding PDF later (Phase 4) does not touch the rest of the code.
"""

from pathlib import Path

import pandas as pd


MAX_BYTES = 10 * 1024 * 1024     # a monthly statement is far smaller; bigger files are refused
MAX_ROWS = 50_000
ALLOWED = (".csv", ".xlsx")       # .xlsm (macros) and old .xls are refused


class UnsupportedFormat(Exception):
    pass


class FileTooLarge(Exception):
    pass


def load_statement(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in ALLOWED:
        raise UnsupportedFormat(f"Only {', '.join(ALLOWED)} files are accepted, not '{suffix}': {path.name}")
    if path.stat().st_size > MAX_BYTES:
        raise FileTooLarge(f"{path.name} is over {MAX_BYTES // (1024 * 1024)} MB")
    if suffix == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, nrows=MAX_ROWS + 1)
    else:
        df = _load_excel(path)   # openpyxl reads stored values; it never runs formulas or macros
    if len(df) > MAX_ROWS:
        raise FileTooLarge(f"{path.name} has more than {MAX_ROWS:,} rows")

    df.columns = [str(c).strip() for c in df.columns]
    # Drop rows that are completely empty (common at the end of exports).
    df = df[~(df.apply(lambda r: all(str(v).strip() == "" for v in r), axis=1))]
    return df.reset_index(drop=True)


def _load_excel(path: Path) -> pd.DataFrame:
    """Excel statements often start with a title and blank rows.

    The header is taken as the first row with at least two filled cells.
    """
    raw = pd.read_excel(path, header=None, dtype=str).fillna("")
    header_idx = 0
    for idx, row in raw.iterrows():
        filled = sum(1 for v in row if str(v).strip())
        if filled >= 2:
            header_idx = idx
            break
    headers = [str(v).strip() for v in raw.iloc[header_idx]]
    body = raw.iloc[header_idx + 1:].copy()
    body.columns = headers
    # Remove columns with no header (empty spill-over cells).
    body = body.loc[:, [h for h in headers if h]]
    return body


def load_internal_bookings(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)
