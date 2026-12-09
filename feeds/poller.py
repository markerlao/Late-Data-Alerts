# Records when each day's ECB euro FX reference rates first show up on the feed.
# Runs hourly from the poll-feeds workflow and writes to the data-log branch.
import argparse
import csv
import os
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
CUBE_TAG = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}Cube"
COLUMNS = ["source", "data_date", "first_seen_utc", "last_modified_utc"]


class EcbFxSource:
    name = "ecb_fx"

    def parse(self, xml_text):
        root = ET.fromstring(xml_text)
        for cube in root.iter(CUBE_TAG):
            if "time" in cube.attrib:
                return cube.attrib["time"]
        raise ValueError("no Cube with a time attribute found")

    def fetch(self):
        request = urllib.request.Request(ECB_URL, headers={"User-Agent": "late-data-alerts-poller"})
        with urllib.request.urlopen(request, timeout=30) as response:
            xml_text = response.read().decode("utf-8")
            header = response.headers.get("Last-Modified")

        data_date = self.parse(xml_text)
        # hourly cron is coarse, Last-Modified gives the real publish time
        last_modified = ""
        if header:
            parsed = parsedate_to_datetime(header).astimezone(timezone.utc)
            last_modified = parsed.strftime("%Y-%m-%dT%H:%M:%SZ")
        return data_date, last_modified


class ArrivalLog:
    def __init__(self, path):
        self.path = path

    def has(self, source, data_date):
        if not os.path.exists(self.path):
            return False
        with open(self.path, newline="") as f:
            for row in csv.DictReader(f):
                if row["source"] == source and row["data_date"] == data_date:
                    return True
        return False

    def record(self, source, data_date, first_seen_utc, last_modified_utc):
        if self.has(source, data_date):
            return False

        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        is_new_file = not os.path.exists(self.path)

        with open(self.path, "a", newline="") as f:
            writer = csv.writer(f)
            if is_new_file:
                writer.writerow(COLUMNS)
            writer.writerow([source, data_date, first_seen_utc, last_modified_utc])
        return True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="data/arrivals.csv")
    args = parser.parse_args(argv)

    log = ArrivalLog(args.log)
    sources = [EcbFxSource()]
    failed = 0

    for source in sources:
        try:
            data_date, last_modified = source.fetch()
        except Exception as error:  # noqa: BLE001 (one bad source must not stop the rest)
            print(f"error: {source.name} failed: {error}", file=sys.stderr)
            failed += 1
            continue

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if log.record(source.name, data_date, now, last_modified):
            print(f"new: {source.name} {data_date} seen at {now}, modified {last_modified}")
        else:
            print(f"seen: {source.name} {data_date} already logged")

    if failed == len(sources):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
