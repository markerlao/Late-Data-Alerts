import csv
from datetime import UTC, date, datetime

from feeds.calendars import BusinessCalendar
from feeds.detector import read_arrivals, run_checks
from feeds.schedule import load_schedules
from feeds.simulate import IncidentSimulator, main, write_csv

CONFIG = "config/sim_feeds.toml"
START = date(2026, 11, 2)
END = date(2026, 12, 18)


def generate(seed=7, start=START, end=END):
    schedules = load_schedules(CONFIG)
    return schedules, IncidentSimulator(schedules, seed).generate(start, end)


def parse(text):
    return datetime.fromisoformat(text)


def test_same_seed_same_output():
    assert generate(7)[1] == generate(7)[1]


def test_different_seed_differs():
    assert generate(7)[1] != generate(8)[1]


def test_no_rows_on_closed_days():
    _, (_, incidents) = generate(start=date(2026, 12, 19), end=date(2026, 12, 31))
    assert all(date.fromisoformat(row["data_date"]).weekday() < 5 for row in incidents)
    ecb_days = [row["data_date"] for row in incidents if row["feed"] == "ecb_fx"]
    assert "2026-12-25" not in ecb_days
    assert "2026-12-26" not in ecb_days
    assert "2026-12-24" in ecb_days
    sg = BusinessCalendar("SG")
    for row in incidents:
        if row["feed"] == "sg_ref_data":
            assert sg.is_business_day(date.fromisoformat(row["data_date"]))


def test_truth_matches_cutoff():
    schedules, (_, incidents) = generate()
    assert incidents
    for row in incidents:
        schedule = schedules[row["feed"]]
        day = date.fromisoformat(row["data_date"])
        cutoff = schedule.late_at(day).astimezone(UTC)
        if row["published_utc"] == "":
            assert row["truth"] == "missing"
            assert row["minutes_after_cutoff"] == ""
            continue
        published = parse(row["published_utc"])
        if published > cutoff:
            assert row["truth"] == "late"
            assert row["minutes_after_cutoff"] == int((published - cutoff).total_seconds() // 60)
        else:
            assert row["truth"] == "ok"
            assert row["minutes_after_cutoff"] == ""


def test_arrival_rows():
    _, (arrivals, incidents) = generate()
    seen = {(row["source"], row["data_date"]): row for row in arrivals}
    assert len(seen) == len(arrivals)
    for row in incidents:
        arrival = seen.get((row["feed"], row["data_date"]))
        if row["outcome"] == "missing":
            assert arrival is None
            continue
        assert arrival is not None
        if row["outcome"] == "no_header":
            assert arrival["last_modified_utc"] == ""
        else:
            assert parse(arrival["first_seen_utc"]) >= parse(arrival["last_modified_utc"])


def test_detector_agrees_with_truth(tmp_path):
    schedules, (arrivals, incidents) = generate(seed=7)
    path = str(tmp_path / "arrivals.csv")
    write_csv(path, ["source", "data_date", "first_seen_utc", "last_modified_utc"], arrivals)

    as_of = datetime(2026, 12, 20, tzinfo=UTC)
    checks = run_checks(read_arrivals(path), schedules, START, as_of)
    status = {(check.feed, check.day.isoformat()): check.status for check in checks}

    expected = {"ok": "on_time", "late": "late", "missing": "missing"}
    graded = 0
    for row in incidents:
        if row["outcome"] == "no_header":
            continue
        got = status[(row["feed"], row["data_date"])]
        assert got == expected[row["truth"]], row
        graded += 1
    assert graded > 100


def test_main_writes_files(tmp_path, capsys):
    out = str(tmp_path / "out")
    assert main(["--out", out]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines] == ["ok", "late", "missing", "wrote"]
    with open(tmp_path / "out" / "incidents.csv", newline="") as f:
        assert len(list(csv.DictReader(f))) > 0
