import csv

import pytest

from feeds.poller import ArrivalLog, EcbFxSource, main

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
                 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <gesmes:subject>Reference rates</gesmes:subject>
  <gesmes:Sender>
    <gesmes:name>European Central Bank</gesmes:name>
  </gesmes:Sender>
  <Cube>
    <Cube time="2026-12-08">
      <Cube currency="USD" rate="1.0562"/>
      <Cube currency="JPY" rate="161.20"/>
    </Cube>
  </Cube>
</gesmes:Envelope>
"""

NO_TIME_XML = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
                 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <Cube>
    <Cube currency="USD" rate="1.0562"/>
  </Cube>
</gesmes:Envelope>
"""


def read_rows(path):
    with open(path, newline="") as f:
        return list(csv.reader(f))


def test_parse_finds_data_date():
    assert EcbFxSource().parse(SAMPLE_XML) == "2026-12-08"


def test_parse_raises_without_time_cube():
    with pytest.raises(ValueError):
        EcbFxSource().parse(NO_TIME_XML)


def test_arrival_log_dedupes(tmp_path):
    path = tmp_path / "sub" / "arrivals.csv"
    log = ArrivalLog(str(path))

    assert log.record("ecb_fx", "2026-12-08", "2026-12-08T15:10:00Z", "2026-12-08T15:01:00Z")
    assert read_rows(path) == [
        ["source", "data_date", "first_seen_utc", "last_modified_utc"],
        ["ecb_fx", "2026-12-08", "2026-12-08T15:10:00Z", "2026-12-08T15:01:00Z"],
    ]

    assert not log.record("ecb_fx", "2026-12-08", "2026-12-08T16:10:00Z", "")
    assert len(read_rows(path)) == 2

    assert log.record("ecb_fx", "2026-12-09", "2026-12-09T15:10:00Z", "")
    assert len(read_rows(path)) == 3


def test_main_writes_row(tmp_path, monkeypatch):
    monkeypatch.setattr(EcbFxSource, "fetch", lambda self: ("2026-12-08", "2026-12-08T15:01:00Z"))
    path = tmp_path / "arrivals.csv"

    assert main(["--log", str(path)]) == 0

    rows = read_rows(path)
    assert len(rows) == 2
    assert rows[1][0] == "ecb_fx"
    assert rows[1][1] == "2026-12-08"
    assert rows[1][3] == "2026-12-08T15:01:00Z"


def test_main_returns_1_when_all_sources_fail(tmp_path, monkeypatch):
    def broken_fetch(self):
        raise OSError("no network")

    monkeypatch.setattr(EcbFxSource, "fetch", broken_fetch)
    path = tmp_path / "arrivals.csv"

    assert main(["--log", str(path)]) == 1
    assert not path.exists()
