"""Recompute the Bank of Russia series used in the OSINT report."""

import argparse
import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree


def fetch_series(currency_id, start, end):
    query = urlencode({
        "date_req1": start.strftime("%d/%m/%Y"),
        "date_req2": end.strftime("%d/%m/%Y"),
        "VAL_NM_RQ": currency_id,
    })
    with urlopen(f"https://www.cbr.ru/scripts/XML_dynamic.asp?{query}", timeout=30) as response:
        root = ElementTree.parse(response).getroot()

    rates = {}
    for record in root.findall("Record"):
        day = datetime.strptime(record.attrib["Date"], "%d.%m.%Y").date()
        value = Decimal(record.findtext("Value").replace(",", "."))
        nominal = int(record.findtext("Nominal"))
        if not value.is_finite() or value <= 0 or nominal <= 0:
            raise ValueError(f"Invalid quotation for {currency_id} on {day}")
        rate = value / nominal
        if day in rates and rates[day] != rate:
            raise ValueError(f"Conflicting quotation for {currency_id} on {day}")
        rates[day] = rate
    if not rates:
        raise ValueError(f"No observations for {currency_id} between {start} and {end}")
    return rates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 7))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 6))
    parser.add_argument("--out", type=Path, default=Path("cbr-report.csv"))
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("--start must precede or equal --end")

    usd = fetch_series("R01235", args.start, args.end)
    eur = fetch_series("R01239", args.start, args.end)
    observed = sorted(usd.keys() | eur.keys())
    crosses = {day: (eur[day] / usd[day]).quantize(Decimal("0.0001"))
               for day in usd.keys() & eur.keys()}
    with args.out.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["date", "USD/RUB", "EUR/RUB", "EUR/USD"])
        for day in observed:
            writer.writerow([day, usd.get(day), eur.get(day), crosses.get(day)])

    print(f"USD: {len(usd)} observations; EUR: {len(eur)}; cross: {len(crosses)}")
    for name, series in [("USD/RUB", usd), ("EUR/RUB", eur)]:
        first, last = min(series), max(series)
        low, high = min(series, key=series.get), max(series, key=series.get)
        print(f"{name}: {series[first]:.4f} ({first}) -> {series[last]:.4f} ({last}); "
              f"change {series[last] - series[first]:+.4f}")
        print(f"  min {series[low]:.4f} ({low}), max {series[high]:.4f} ({high}), "
              f"range {series[high] - series[low]:.4f}")
    if crosses:
        latest = max(crosses)
        print(f"EUR/USD: {crosses[latest]:.4f} ({latest})")
    print(f"CSV: {args.out}")


if __name__ == "__main__":
    main()
