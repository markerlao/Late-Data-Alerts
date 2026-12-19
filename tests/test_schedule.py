from datetime import UTC, date

import pytest

from feeds.poller import EcbFxSource
from feeds.schedule import load_schedules, main

GOOD = """
[[feed]]
name = "x"
calendar = "US"
timezone = "America/New_York"
expected_by = 09:00:00
late_after = 09:30:00
"""


def write_config(tmp_path, text):
    path = tmp_path / "feeds.toml"
    path.write_text(text)
    return str(path)


def test_real_config_loads():
    schedules = load_schedules("config/feeds.toml")
    assert EcbFxSource.name in schedules
    assert schedules["ecb_fx"].calendar == "TARGET"


@pytest.mark.parametrize(
    "day, hour",
    [(date(2026, 12, 16), 15), (date(2026, 7, 15), 14)],
)
def test_expected_at_utc_follows_dst(day, hour):
    feed = load_schedules("config/feeds.toml")["ecb_fx"]
    moment = feed.expected_at(day).astimezone(UTC)
    assert (moment.hour, moment.minute) == (hour, 0)


def test_us_feed_converts(tmp_path):
    feed = load_schedules(write_config(tmp_path, GOOD))["x"]
    assert feed.expected_at(date(2026, 12, 16)).astimezone(UTC).hour == 14
    assert feed.late_at(date(2026, 7, 15)).astimezone(UTC).hour == 13
    assert feed.late_at(date(2026, 7, 15)).astimezone(UTC).minute == 30


@pytest.mark.parametrize(
    "old, new, word",
    [
        ('name = "x"', 'name = ""', "name"),
        ('calendar = "US"', 'calendar = "MARS"', "calendar"),
        ('"America/New_York"', '"Nowhere/City"', "timezone"),
        ('"America/New_York"', "5", "timezone"),
        ("09:00:00", '"09:00"', "quotes"),
        ("09:30:00", "09:00:00", "later"),
        ("09:30:00", "08:00:00", "later"),
        ("late_after = 09:30:00", "late_afer = 09:30:00", "late_afer"),
        ("late_after = 09:30:00\n", "", "late_after"),
        ("calendar = ", "colour = 1\ncalendar = ", "colour"),
    ],
)
def test_bad_config_raises(tmp_path, old, new, word):
    path = write_config(tmp_path, GOOD.replace(old, new))
    with pytest.raises(ValueError, match=word):
        load_schedules(path)


@pytest.mark.parametrize(
    "extra, word",
    [
        ('impact = "urgent"', "impact"),
        ('consumers = "eod_pnl"', "consumers"),
        ('consumers = ["eod_pnl", ""]', "consumers"),
    ],
)
def test_bad_optional_fields(tmp_path, extra, word):
    with pytest.raises(ValueError, match=word):
        load_schedules(write_config(tmp_path, GOOD + extra))


def test_optional_fields_default(tmp_path):
    feed = load_schedules(write_config(tmp_path, GOOD))["x"]
    assert feed.consumers == []
    assert feed.impact == "normal"


def test_real_config_has_consumers():
    feed = load_schedules("config/feeds.toml")["ecb_fx"]
    assert feed.consumers == ["eod_pnl", "fx_risk_report"]
    assert feed.impact == "high"


def test_bad_config_names_the_feed(tmp_path):
    path = write_config(tmp_path, GOOD.replace("late_after =", "late_afer ="))
    with pytest.raises(ValueError, match="'x'"):
        load_schedules(path)


def test_duplicate_names(tmp_path):
    path = write_config(tmp_path, GOOD + GOOD)
    with pytest.raises(ValueError, match="duplicate"):
        load_schedules(path)


def test_empty_file(tmp_path):
    with pytest.raises(ValueError, match="entries"):
        load_schedules(write_config(tmp_path, ""))


def test_main_prints_one_line_per_feed(capsys):
    assert main(["--day", "2026-12-16"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert "ecb_fx TARGET 2026-12-16 expected 16:00 CET (15:00 UTC)" in out


def test_owner_defaults_to_none(tmp_path):
    feed = load_schedules(write_config(tmp_path, GOOD))["x"]
    assert feed.owner is None


def test_owner_loads(tmp_path):
    feed = load_schedules(write_config(tmp_path, GOOD + 'owner = "team-a"\n'))["x"]
    assert feed.owner == "team-a"
    assert load_schedules("config/feeds.toml")["ecb_fx"].owner == "fx-data-oncall"


@pytest.mark.parametrize("owner", ['""', '"  "', "5"])
def test_bad_owner_raises(tmp_path, owner):
    with pytest.raises(ValueError, match="owner"):
        load_schedules(write_config(tmp_path, GOOD + f"owner = {owner}\n"))
