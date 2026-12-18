from datetime import date, time

import pytest

from feeds.detector import Check
from feeds.schedule import FeedSchedule
from feeds.severity import SeverityRanker, format_alert, main

DAY = date(2026, 12, 16)

LOG_HEADER = "source,data_date,first_seen_utc,last_modified_utc\n"


def make_schedule(name="ecb_fx", impact="normal", consumers=None):
    return FeedSchedule(
        name, "TARGET", "Europe/Berlin", time(16, 0), time(16, 30), consumers, impact
    )


def make_ranker(impact="normal", consumers=None):
    return SeverityRanker({"ecb_fx": make_schedule("ecb_fx", impact, consumers)})


@pytest.mark.parametrize(
    "status, minutes, impact, level",
    [
        ("late", 30, "normal", "low"),
        ("late", 59, "normal", "low"),
        ("late", 60, "normal", "medium"),
        ("late", 239, "normal", "medium"),
        ("late", 240, "normal", "high"),
        ("missing", 30, "normal", "medium"),
        ("missing", 300, "normal", "critical"),
        ("late", 300, "high", "critical"),
        # clamped at the top
        ("missing", 300, "high", "critical"),
        # clamped at the bottom
        ("late", 30, "low", "low"),
        ("late", 120, "low", "low"),
        ("unknown", 0, "high", "low"),
    ],
)
def test_levels(status, minutes, impact, level):
    alert = make_ranker(impact).assess(Check("ecb_fx", DAY, status, minutes, None))
    assert alert.level == level


@pytest.mark.parametrize("status", ["on_time", "waiting", "closed"])
def test_not_alerts(status):
    assert make_ranker().assess(Check("ecb_fx", DAY, status, 0, None)) is None


def test_reasons():
    alert = make_ranker("high", ["eod_pnl"]).assess(Check("ecb_fx", DAY, "missing", 300, None))
    assert alert.reasons == ["5h late", "still missing", "high impact"]
    assert alert.consumers == ["eod_pnl"]


def test_unknown_reason():
    alert = make_ranker().assess(Check("ecb_fx", DAY, "unknown", 0, "note"))
    assert alert.reasons == ["no publish time"]


def test_rank_order():
    ranker = SeverityRanker({"a": make_schedule("a"), "b": make_schedule("b", "high")})
    checks = [
        Check("a", date(2026, 12, 16), "late", 30, None),
        Check("b", date(2026, 12, 15), "late", 120, None),
        Check("a", date(2026, 12, 17), "missing", 300, None),
        Check("b", date(2026, 12, 16), "late", 30, None),
        Check("a", date(2026, 12, 14), "late", 300, None),
        Check("b", date(2026, 12, 17), "unknown", 0, None),
        Check("a", date(2026, 12, 15), "on_time", 0, None),
    ]
    got = [(a.check.feed, a.check.day.day, a.level) for a in ranker.rank(checks)]
    assert got == [
        ("a", 17, "critical"),
        ("a", 14, "high"),
        ("b", 15, "high"),
        ("b", 16, "medium"),
        ("a", 16, "low"),
        ("b", 17, "low"),
    ]


def test_same_level_missing_before_late():
    # both come out as high
    checks = [
        Check("ecb_fx", date(2026, 12, 15), "late", 300, None),
        Check("ecb_fx", date(2026, 12, 16), "missing", 120, None),
    ]
    alerts = make_ranker().rank(checks)
    assert [a.level for a in alerts] == ["high", "high"]
    assert [a.check.status for a in alerts] == ["missing", "late"]


def test_format_alert():
    alert = make_ranker("high", ["eod_pnl", "fx_risk_report"]).assess(
        Check("ecb_fx", DAY, "missing", 300, None)
    )
    assert format_alert(alert, 6) == (
        "critical ecb_fx 2026-12-16 Wed missing  +300m  -> eod_pnl, fx_risk_report"
        "  (5h late, still missing, high impact)"
    )


def test_format_alert_no_consumers():
    alert = make_ranker().assess(Check("ecb_fx", DAY, "late", 45, None))
    assert "-> nobody listed" in format_alert(alert, 6)


def write_log(tmp_path, rows):
    path = tmp_path / "arrivals.csv"
    path.write_text(LOG_HEADER + rows)
    return str(path)


def test_main_ranked_queue(tmp_path, capsys):
    log = write_log(tmp_path, "ecb_fx,2026-12-16,2026-12-16T16:00:00Z,2026-12-16T15:45:00Z\n")
    code = main(["--log", log, "--as-of", "2026-12-17T20:00:00Z", "--from", "2026-12-16"])
    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("critical")
    assert "2026-12-17" in lines[0]
    assert "missing" in lines[0]
    assert "2026-12-16" in lines[1]
    assert "late" in lines[1]


def test_main_no_alerts(tmp_path, capsys):
    log = write_log(tmp_path, "ecb_fx,2026-12-16,2026-12-16T15:10:00Z,2026-12-16T14:56:00Z\n")
    code = main(["--log", log, "--as-of", "2026-12-16T20:00:00Z"])
    assert code == 0
    assert capsys.readouterr().out == "no alerts\n"


def test_main_missing_log(tmp_path, capsys):
    assert main(["--log", str(tmp_path / "nope.csv")]) == 1
    assert "not found" in capsys.readouterr().err
