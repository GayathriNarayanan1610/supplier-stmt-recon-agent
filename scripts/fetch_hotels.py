"""Download the public Hotel Booking Demand dataset used by the at-scale evaluation.

Source: Antonio, N., de Almeida, A. and Nunes, L. (2019). "Hotel booking demand datasets."
Data in Brief 22, 41-49. https://doi.org/10.1016/j.dib.2018.11.126 (open-access article, CC BY 4.0).
About 119,000 real bookings from a city hotel and a resort hotel in Portugal, 2015-2017.
Copy used here: the TidyTuesday cleaned version (rfordatascience/tidytuesday, 2020-02-11).

The file (about 17 MB) is downloaded to data/external/ and is not committed to the repository.

Run:  python scripts/fetch_hotels.py
"""

import sys
import urllib.request
from pathlib import Path

URL = ("https://raw.githubusercontent.com/rfordatascience/tidytuesday/main/"
       "data/2020/2020-02-11/hotels.csv")
TARGET = Path(__file__).resolve().parent.parent / "data" / "external" / "hotels.csv"
EXPECTED_HEADER = "hotel,is_canceled,lead_time,arrival_date_year,arrival_date_month"


def main() -> int:
    if TARGET.exists():
        print(f"Already downloaded: {TARGET}")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {URL} ...")
    urllib.request.urlretrieve(URL, TARGET)
    with TARGET.open(encoding="utf-8") as f:
        if not f.readline().startswith(EXPECTED_HEADER):
            TARGET.unlink()
            print("Downloaded file does not look like the hotels dataset; removed it.")
            return 1
    print(f"Saved {TARGET.stat().st_size / 1e6:.1f} MB to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
