from datetime import UTC, date, datetime

import pytest

from feeds.detector import LatenessDetector, check_days, main, read_arrivals, run_checks
from feeds.schedule import load_schedules

# real config: ecb_fx, Berlin 16:00 expected, 16:30 late (15:00 / 15:30 UTC in winter)
FEED = load_schedules("config/feeds.toml")["ecb_fx"]
DEC = date(2026, 12, 16)
JUL = date(2026, 7, 15)


def utc(day, hour, minute, second=0):
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=UTC)


def run(day, published, seen, checked):
    return LatenessDetector(FEED).check(day, published, seen, checked)


@pytest.mark.parametrize(
    "day, published, seen, checked, status, late",
    [
        (DEC, utc(DEC, 14, 56), utc(DEC, 17, 56), utc(DEC, 20, 0), "on_time", 0),
        (DEC, utc(DEC, 15, 30), utc(DEC, 17, 0), utc(DEC, 20, 0), "on_time", 0),
        (DEC, utc(DEC, 15, 30, 1), utc(DEC, 17, 0), utc(DEC, 20, 0), "late", 30),
        (DEC, utc(DEC, 15, 45), utc(DEC, 17, 0), utc(DEC, 20, 0), "late", 45),
        (JUL, utc(JUL, 14, 31), utc(JUL, 15, 0), utc(JUL, 20, 0), "late", 31),
        (JUL, utc(JUL, 14, 30), utc(JUL, 15, 0), utc(JUL, 20, 0), "on_time", 0),
        (DEC, None, None, utc(DEC, 15, 0), "waiting", 0),
        (DEC, None, None, utc(DEC, 15, 30), "waiting", 0),
        (DEC, None, None, utc(DEC, 15, 59, 59), "missing", 59),
        (DEC, None, None, utc(DEC, 18, 0), "missing", 180),
        # blank Last-Modified: seen early is fine, seen late proves nothing
        (DEC, None, utc(DEC, 15, 10), utc(DEC, 20, 0), "on_time", 0),
        (DEC, None, utc(DEC, 17, 0), utc(DEC, 20, 0), "unknown", 0),
        # real pattern: published on time, poller only saw it the next day
        (DEC, utc(DEC, 14, 56), utc(DEC, 23, 0), utc(DEC, 23, 30), "on_time", 0),
        # not seen yet at checked_at, so as if there was no row
        (DEC, utc(DEC, 14, 56), utc(DEC, 18, 0), utc(DEC, 16, 0), "missing", 60),
        (DEC, utc(DEC, 14, 56), utc(DEC, 18, 0), utc(DEC, 15, 10), "waiting", 0),
        (DEC, utc(DEC, 15, 40), utc(DEC, 15, 50), utc(DEC, 15, 45), "missing", 45),
    ],
)
def test_statuses(day, published, seen, checked, status, late):
    check = run(day, published, seen, checked)
    assert (check.status, check.minutes_late) == (status, late)


def test_next_day_first_seen_on_time():
    seen = datetime(2026, 12, 17, 4, 8, tzinfo=UTC)
    checked = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    assert run(DEC, utc(DEC, 14, 56), seen, checked).status == "on_time"


def test_unknown_has_note():
    assert run(DEC, None, utc(DEC, 17, 0), utc(DEC, 20, 0)).note


@pytest.mark.parametrize(
    "day, reason",
    [(date(2026, 12, 25), "Christmas"), (date(2026, 12, 19), "weekend")],
)
def test_closed_day_is_not_missing(day, reason):
    check = run(day, None, None, utc(day, 23, 0))
    assert check.status == "closed"
    assert reason in check.note


def test_naive_checked_at():
    with pytest.raises(ValueError, match="aware"):
        run(DEC, None, None, datetime(2026, 12, 16, 20, 0))  # noqa: DTZ001


def test_friday_to_monday():
    arrivals = {("ecb_fx", date(2026, 12, 11)): (utc(date(2026, 12, 11), 14, 56), None)}
    checks = check_days(FEED, arrivals, date(2026, 12, 11), utc(date(2026, 12, 14), 12, 0))
    assert [(c.day.day, c.status) for c in checks] == [
        (11, "on_time"),
        (12, "closed"),
        (13, "closed"),
        (14, "waiting"),
    ]


def test_as_of_rolls_to_next_local_day():
    # 23:30 UTC is already 00:30 the next day in Frankfurt
    checks = check_days(FEED, {}, date(2026, 12, 16), utc(DEC, 23, 30))
    assert [(c.day.day, c.status) for c in checks] == [(16, "missing"), (17, "waiting")]


LOG = """source,data_date,first_seen_utc,last_modified_utc
ecb_fx,2026-12-14,2026-12-14T15:37:36Z,2026-12-14T14:56:16Z
ecb_fx,2026-12-14,2026-12-15T01:00:00Z,2026-12-14T16:00:00Z
ecb_fx,2026-12-15,2026-12-16T06:32:41Z,2026-12-15T15:45:00Z
ecb_fx,2026-12-16,2026-12-16T17:56:52Z,
"""


def write_log(tmp_path):
    path = tmp_path / "arrivals.csv"
    path.write_text(LOG)
    return str(path)


def test_read_arrivals_keeps_first_and_blank_is_none(tmp_path):
    arrivals = read_arrivals(write_log(tmp_path))
    assert len(arrivals) == 3
    assert arrivals[("ecb_fx", date(2026, 12, 14))][0] == utc(date(2026, 12, 14), 14, 56, 16)
    assert arrivals[("ecb_fx", date(2026, 12, 16))][0] is None


def test_cli_output(tmp_path, capsys):
    code = main(["--log", write_log(tmp_path), "--as-of", "2026-12-17T17:00:00Z"])
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "ecb_fx 2026-12-14 Mon on_time",
        "ecb_fx 2026-12-15 Tue late     +45m",
        "ecb_fx 2026-12-16 Wed unknown  [no Last-Modified, first seen after cutoff]",
        "ecb_fx 2026-12-17 Thu missing  +120m",
    ]


def test_run_checks_default_start(tmp_path):
    arrivals = read_arrivals(write_log(tmp_path))
    schedules = load_schedules("config/feeds.toml")
    checks = run_checks(arrivals, schedules, None, utc(date(2026, 12, 17), 17, 0))
    assert [(c.feed, c.day.day) for c in checks] == [("ecb_fx", d) for d in (14, 15, 16, 17)]


def test_cli_from(tmp_path, capsys):
    main(["--log", write_log(tmp_path), "--as-of", "2026-12-17T17:00:00Z", "--from", "2026-12-17"])
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_cli_missing_log(tmp_path, capsys):
    assert main(["--log", str(tmp_path / "nope.csv")]) == 1
    assert "not found" in capsys.readouterr().err


def test_cli_as_of_without_offset(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["--log", write_log(tmp_path), "--as-of", "2026-12-17T12:00:00"])
    assert "offset" in capsys.readouterr().err
