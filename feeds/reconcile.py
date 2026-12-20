# Cross-checks the ECB EUR/USD rate against a second free source, to catch a wrong or stale rate.
import argparse
import csv
import json
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

from feeds.poller import CUBE_TAG, ECB_URL

OPEN_ER_URL = "https://open.er-api.com/v6/latest/EUR"
USER_AGENT = "late-data-alerts-poller"
# the two sources fix at different times of day, so normal moves of a few dozen bps shouldn't
# alert. a wrong, stale or inverted rate is way past 1%
DEFAULT_THRESHOLD_BPS = 100
COLUMNS = [
    "checked_utc",
    "primary_date",
    "primary_rate",
    "secondary_date",
    "secondary_rate",
    "gap_bps",
    "threshold_bps",
    "breached",
]


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


class EcbRateSource:
    name = "ecb"

    def parse(self, xml_text):
        root = ET.fromstring(xml_text)
        date_text = None
        rate = None
        for cube in root.iter(CUBE_TAG):
            if "time" in cube.attrib:
                date_text = cube.attrib["time"]
            if cube.attrib.get("currency") == "USD":
                rate = float(cube.attrib["rate"])
        if date_text is None or rate is None:
            raise ValueError("ecb xml has no date or no USD rate")
        return date_text, rate

    def fetch(self):
        return self.parse(download(ECB_URL))


class OpenErApiSource:
    name = "er-api"

    def parse(self, json_text):
        data = json.loads(json_text)
        if data.get("result") != "success":
            raise ValueError(f"er-api result was {data.get('result')!r}")
        rates = data.get("rates", {})
        if "USD" not in rates:
            raise ValueError("er-api has no USD rate")
        # "Fri, 18 Dec 2026 00:02:31 +0000" -> 2026-12-18
        updated = data["time_last_update_utc"]
        date_text = datetime.strptime(updated, "%a, %d %b %Y %H:%M:%S %z").date().isoformat()
        return date_text, float(rates["USD"])

    def fetch(self):
        return self.parse(download(OPEN_ER_URL))


class Reconciliation:
    def __init__(self, primary_date, primary_rate, secondary_date, secondary_rate, gap_bps, breached):
        self.primary_date = primary_date
        self.primary_rate = primary_rate
        self.secondary_date = secondary_date
        self.secondary_rate = secondary_rate
        self.gap_bps = gap_bps
        self.breached = breached


class RateReconciler:
    def __init__(self, threshold_bps=DEFAULT_THRESHOLD_BPS):
        self.threshold_bps = threshold_bps

    def compare(self, primary, secondary):
        primary_date, primary_rate = primary
        secondary_date, secondary_rate = secondary
        gap = abs(secondary_rate - primary_rate) / primary_rate * 10000
        gap = round(gap, 1)
        return Reconciliation(
            primary_date, primary_rate, secondary_date, secondary_rate, gap, gap > self.threshold_bps
        )


def format_result(result, threshold_bps):
    word = "BREACH" if result.breached else "ok"
    return (
        f"{word} ecb {result.primary_date} {result.primary_rate:.4f} vs "
        f"er-api {result.secondary_date} {result.secondary_rate:.4f} "
        f"gap {result.gap_bps}bps (limit {threshold_bps})"
    )


def append_row(path, result, threshold_bps):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    is_new_file = not os.path.exists(path)
    checked = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if is_new_file:
            writer.writerow(COLUMNS)
        writer.writerow(
            [
                checked,
                result.primary_date,
                result.primary_rate,
                result.secondary_date,
                result.secondary_rate,
                result.gap_bps,
                threshold_bps,
                result.breached,
            ]
        )


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold-bps", type=float, default=DEFAULT_THRESHOLD_BPS)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    try:
        primary = EcbRateSource().fetch()
        secondary = OpenErApiSource().fetch()
    except Exception as error:  # noqa: BLE001 (any fetch or parse failure is exit 1)
        print(f"error: fetch failed: {error}", file=sys.stderr)
        return 1

    result = RateReconciler(args.threshold_bps).compare(primary, secondary)
    print(format_result(result, args.threshold_bps))
    if args.out:
        append_row(args.out, result, args.threshold_bps)
    if result.breached:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
