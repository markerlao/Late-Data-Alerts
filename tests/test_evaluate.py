from datetime import UTC, date, datetime, time

from feeds.evaluate import (
    NaiveReplay,
    Scorecard,
    ToolReplay,
    check_times,
    derive_truth,
    noise_reduction,
    with_poll_first,
)
from feeds.schedule import FeedSchedule

# 2026-12-17 is a Thursday, 12-19 a Saturday, 2025-12-25 a TARGET holiday on a Thursday
DAY = date(2026, 12, 17)
SATURDAY = date(2026, 12, 19)
HOLIDAY = date(2025, 12, 25)


def make_schedules():
    schedule = FeedSchedule(
        "ecb_fx", "TARGET", "Europe/Berlin", time(16, 0), time(16, 30), ["eod_pnl"], "normal", "me"
    )
    return {"ecb_fx": schedule}


def utc(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def test_check_times_cover_start_to_end_plus_one_day():
    times = check_times(date(2026, 12, 1), date(2026, 12, 2))
    assert times[0] == utc(date(2026, 12, 1), 0, 17)
    assert times[-1] == utc(date(2026, 12, 3), 23, 17)
    assert len(times) == 72


def test_naive_fires_every_hour_until_first_seen():
    schedules = make_schedules()
    # berlin 16:00 is 15:00 UTC in december, file first seen at 18:17
    arrivals = {("ecb_fx", DAY): (None, utc(DAY, 18, 17))}
    times = check_times(DAY, DAY)
    messages = NaiveReplay(schedules, DAY, DAY).run(arrivals, times)
    # checks at 15:17, 16:17, 17:17 are after expected and before first seen
    assert messages == [("ecb_fx", DAY)] * 3


def test_naive_fires_on_weekday_holiday_but_not_weekend():
    schedules = make_schedules()
    holiday_messages = NaiveReplay(schedules, HOLIDAY, HOLIDAY).run({}, check_times(HOLIDAY, HOLIDAY))
    assert len(holiday_messages) > 0
    weekend = NaiveReplay(schedules, SATURDAY, SATURDAY)
    assert weekend.run({}, check_times(SATURDAY, SATURDAY)) == []


def test_tool_sends_one_notice_for_a_day_that_stays_missing():
    schedules = make_schedules()
    times = check_times(DAY, DAY)
    messages = ToolReplay(schedules, DAY, DAY).run({}, times)
    # hourly checks at :17 so the first one past the cutoff is +77m (high), then critical at +257m
    days = {day for feed, day in messages}
    assert days == {DAY}
    assert len(messages) == 2


def test_tool_is_quiet_for_an_on_time_day():
    schedules = make_schedules()
    arrivals = {("ecb_fx", DAY): (utc(DAY, 14, 56), utc(DAY, 14, 56))}
    messages = ToolReplay(schedules, DAY, DAY).run(arrivals, check_times(DAY, DAY))
    assert messages == []


def test_poll_first_removes_alert_for_file_published_on_time_but_seen_late():
    schedules = make_schedules()
    arrivals = {("ecb_fx", DAY): (utc(DAY, 14, 56), utc(DAY, 21, 40))}
    times = check_times(DAY, DAY)
    tool = ToolReplay(schedules, DAY, DAY)
    assert len(tool.run(arrivals, times)) > 0
    assert tool.run(with_poll_first(arrivals), times) == []


def test_with_poll_first_keeps_rows_without_publish_time():
    seen = utc(DAY, 20)
    arrivals = {("ecb_fx", DAY): (None, seen)}
    assert with_poll_first(arrivals) == arrivals


def test_derive_truth_from_a_real_style_log():
    schedules = make_schedules()
    # 12-14 missing, 12-15 late, 12-16 ok, 12-17 no header, 12-18 ok
    arrivals = {
        ("ecb_fx", date(2026, 12, 15)): (utc(date(2026, 12, 15), 17), utc(date(2026, 12, 15), 18)),
        ("ecb_fx", date(2026, 12, 16)): (utc(date(2026, 12, 16), 14, 56), utc(date(2026, 12, 16), 20)),
        ("ecb_fx", DAY): (None, utc(DAY, 20)),
        ("ecb_fx", date(2026, 12, 18)): (utc(date(2026, 12, 18), 15, 29), utc(date(2026, 12, 18), 16)),
    }
    truth = derive_truth(arrivals, schedules, date(2026, 12, 14), date(2026, 12, 20))
    assert truth == {
        ("ecb_fx", date(2026, 12, 14)): "missing",
        ("ecb_fx", date(2026, 12, 15)): "late",
        ("ecb_fx", date(2026, 12, 16)): "ok",
        ("ecb_fx", date(2026, 12, 18)): "ok",
    }


def test_scorecard_math():
    truth = {
        ("a", date(2026, 12, 1)): "late",
        ("a", date(2026, 12, 2)): "missing",
        ("a", date(2026, 12, 3)): "ok",
    }
    # day 1 twice, day 3 once (false alarm), day 4 not in truth (holiday)
    messages = [
        ("a", date(2026, 12, 1)),
        ("a", date(2026, 12, 1)),
        ("a", date(2026, 12, 3)),
        ("a", date(2026, 12, 4)),
    ]
    card = Scorecard(messages, truth)
    assert card.messages == 4
    assert card.days_alerted == 3
    assert card.bad_days == 2
    assert card.caught == 1
    assert card.day_precision == 1 / 3
    assert card.recall == 0.5
    assert card.message_precision == 0.5


def test_scorecard_divide_by_zero_is_none():
    card = Scorecard([], {("a", DAY): "ok"})
    assert card.day_precision is None
    assert card.recall is None
    assert card.message_precision is None


def test_noise_reduction():
    assert noise_reduction(25, 100) == 0.75
    assert noise_reduction(0, 0) is None
