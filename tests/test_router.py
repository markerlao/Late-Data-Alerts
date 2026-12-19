from datetime import date, time

import pytest

from feeds import router
from feeds.detector import Check
from feeds.router import (
    AlertDeduper,
    AlertRouter,
    Notice,
    format_message,
    main,
    process,
)
from feeds.schedule import FeedSchedule
from feeds.severity import Alert, SeverityRanker

DAY = date(2026, 12, 17)
LOG_HEADER = "source,data_date,first_seen_utc,last_modified_utc\n"

CONFIG = """
[[feed]]
name = "ecb_fx"
calendar = "TARGET"
timezone = "Europe/Berlin"
expected_by = 16:00:00
late_after = 16:30:00
consumers = ["eod_pnl"]
impact = "normal"
owner = "fx-data-oncall"
"""


def make_schedule(owner=None, impact="normal", consumers=None):
    return FeedSchedule(
        "ecb_fx", "TARGET", "Europe/Berlin", time(16, 0), time(16, 30), consumers, impact, owner
    )


def make_alert(level="high", day=DAY, status="missing", minutes=31, consumers=None):
    check = Check("ecb_fx", day, status, minutes, None)
    return Alert(check, level, [], consumers or [])


def test_deduper_flow():
    deduper = AlertDeduper()
    assert deduper.decide(make_alert("medium")) == "new"
    assert deduper.decide(make_alert("medium")) is None
    assert deduper.decide(make_alert("high")) == "escalated"
    assert deduper.decide(make_alert("medium")) is None
    assert deduper.decide(make_alert("high")) is None
    assert deduper.decide(make_alert("medium", day=date(2026, 12, 18))) == "new"


def test_deduper_round_trip(tmp_path):
    path = str(tmp_path / "state" / "alert_state.json")
    deduper = AlertDeduper()
    deduper.decide(make_alert("high"))
    deduper.save(path)
    loaded = AlertDeduper.load(path)
    assert loaded.sent == {"ecb_fx|2026-12-17": "high"}
    assert loaded.decide(make_alert("high")) is None


def test_deduper_load_missing(tmp_path):
    assert AlertDeduper.load(str(tmp_path / "nope.json")).sent == {}


@pytest.mark.parametrize(
    "level, destination",
    [("critical", "page"), ("high", "page"), ("medium", "channel"), ("low", "digest")],
)
def test_route_destinations(level, destination):
    notice = AlertRouter({"ecb_fx": make_schedule("team-a")}).route(make_alert(level), "new")
    assert notice.destination == destination
    assert notice.owner == "team-a"
    assert notice.kind == "new"


def test_route_default_owner():
    notice = AlertRouter({"ecb_fx": make_schedule()}).route(make_alert(), "new")
    assert notice.owner == "data-alerts"


def test_process_dedupes_in_batch():
    alerts = [make_alert("high"), make_alert("high")]
    notices = process(alerts, AlertDeduper(), AlertRouter({"ecb_fx": make_schedule()}))
    assert len(notices) == 1
    assert notices[0].alert is alerts[0]


def test_format_message_missing():
    schedule = make_schedule("fx-data-oncall", "high", ["eod_pnl", "fx_risk_report"])
    alert = SeverityRanker({"ecb_fx": schedule}).assess(Check("ecb_fx", DAY, "missing", 31, None))
    assert alert.level == "high"
    notice = AlertRouter({"ecb_fx": schedule}).route(alert, "new")
    assert format_message(notice, schedule) == (
        "[HIGH] ecb_fx 2026-12-17 still missing, 31m past 16:00 Europe/Berlin"
        " | paging @fx-data-oncall | blocks eod_pnl, fx_risk_report"
    )


def test_format_message_late_and_unknown():
    schedule = make_schedule("team-a")
    late = Notice(make_alert("medium", status="late", minutes=125), "new", "channel", "team-a")
    assert format_message(late, schedule) == (
        "[MEDIUM] ecb_fx 2026-12-17 arrived 2h late | owner @team-a"
    )
    unknown = Notice(make_alert("low", status="unknown", minutes=0), "new", "digest", "team-a")
    assert format_message(unknown, schedule) == (
        "[LOW] ecb_fx 2026-12-17 arrived after the cutoff, no publish time | owner @team-a"
    )


def test_format_message_escalated():
    notice = Notice(make_alert("critical"), "escalated", "page", "team-a")
    message = format_message(notice, make_schedule())
    assert message.startswith("(escalated) [CRITICAL]")
    assert "| paging @team-a" in message


def run_main(tmp_path, as_of):
    log = tmp_path / "arrivals.csv"
    log.write_text(LOG_HEADER)
    config = tmp_path / "feeds.toml"
    config.write_text(CONFIG)
    return [
        "--log",
        str(log),
        "--config",
        str(config),
        "--state",
        str(tmp_path / "state.json"),
        "--as-of",
        as_of,
        "--from",
        "2026-12-17",
    ]


def test_main_new_then_deduped(tmp_path, capsys):
    argv = run_main(tmp_path, "2026-12-17T16:00:00Z")
    assert main(argv) == 0
    lines = capsys.readouterr().out.splitlines()
    # 17:00 utc is 18:00 berlin, 2h past expected, normal impact missing is high
    assert lines[0].startswith("page")
    assert (tmp_path / "state.json").exists()

    assert main(argv) == 0
    assert capsys.readouterr().out == "no new alerts\n"


def test_main_escalates(tmp_path, capsys):
    # 15:31 utc is 16:31 berlin, so missing +31m is medium for a normal feed
    assert main(run_main(tmp_path, "2026-12-17T15:31:00Z")) == 0
    first = capsys.readouterr().out
    assert first.startswith("channel")
    assert "(escalated)" not in first

    # 20:00 utc is 5h past expected, missing is critical
    assert main(run_main(tmp_path, "2026-12-17T20:00:00Z")) == 0
    assert "(escalated)" in capsys.readouterr().out


def test_main_missing_log(tmp_path, capsys):
    assert main(["--log", str(tmp_path / "nope.csv")]) == 1
    assert "not found" in capsys.readouterr().err


def test_poll_with_as_of_rejected():
    with pytest.raises(SystemExit):
        main(["--poll", "--as-of", "2026-12-17T16:00:00Z"])


def test_poll_failure_warns_but_continues(tmp_path, capsys, monkeypatch):
    # no network in tests, fake the poller
    monkeypatch.setattr(router.poller, "main", lambda argv: 1)
    argv = run_main(tmp_path, "2026-12-17T16:00:00Z")
    argv = argv[: argv.index("--as-of")] + ["--poll"]
    assert main(argv) == 0
    assert "warning" in capsys.readouterr().err
