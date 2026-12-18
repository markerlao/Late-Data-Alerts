# Says whether each day's data came on time, from the arrival log the poller writes.
import argparse
import csv
import os
import sys
from datetime import UTC, date, datetime, timedelta

from feeds.calendars import BusinessCalendar
from feeds.schedule import load_schedules


class Check:
    def __init__(self, feed, day, status, minutes_late, note):
        self.feed = feed
        self.day = day
        self.status = status
        self.minutes_late = minutes_late
        self.note = note


def minutes_between(start, end):
    return int((end - start).total_seconds() // 60)


class LatenessDetector:
    def __init__(self, schedule):
        self.schedule = schedule
        self.calendar = BusinessCalendar(schedule.calendar)

    def check(self, day, published_at, first_seen_at, checked_at):
        if checked_at.tzinfo is None:
            raise ValueError("checked_at must be timezone-aware")

        name = self.schedule.name
        reason = self.calendar.closed_reason(day)
        if reason is not None:
            return Check(name, day, "closed", 0, reason)

        # UTC for all the maths, same-zone subtraction would ignore DST shifts
        expected = self.schedule.expected_at(day).astimezone(UTC)
        cutoff = self.schedule.late_at(day).astimezone(UTC)
        checked = checked_at.astimezone(UTC)

        # replaying an old as-of: anything after it wasn't known yet
        if first_seen_at is not None and first_seen_at.astimezone(UTC) > checked:
            published_at = None
            first_seen_at = None
        if published_at is not None and published_at.astimezone(UTC) > checked:
            published_at = None

        if published_at is not None:
            published = published_at.astimezone(UTC)
            if published <= cutoff:
                return Check(name, day, "on_time", 0, None)
            return Check(name, day, "late", minutes_between(expected, published), None)

        if first_seen_at is not None:
            if first_seen_at.astimezone(UTC) <= cutoff:
                return Check(name, day, "on_time", 0, None)
            # poller can see a file hours after it came out, so calling it late would be a guess
            note = "no Last-Modified, first seen after cutoff"
            return Check(name, day, "unknown", 0, note)

        if checked <= cutoff:
            return Check(name, day, "waiting", 0, None)
        return Check(name, day, "missing", minutes_between(expected, checked), None)


def read_arrivals(path):
    arrivals = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            key = (row["source"], date.fromisoformat(row["data_date"]))
            if key in arrivals:
                continue
            published = row["last_modified_utc"].strip()
            published_at = datetime.fromisoformat(published) if published else None
            first_seen_at = datetime.fromisoformat(row["first_seen_utc"])
            arrivals[key] = (published_at, first_seen_at)
    return arrivals


def check_days(schedule, arrivals, start, checked_at):
    detector = LatenessDetector(schedule)
    last = checked_at.astimezone(schedule.timezone).date()
    checks = []
    day = start
    while day <= last:
        published_at, first_seen_at = arrivals.get((schedule.name, day), (None, None))
        checks.append(detector.check(day, published_at, first_seen_at, checked_at))
        day += timedelta(days=1)
    return checks


def parse_as_of(text):
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO timestamp: {text!r}") from None
    if moment.tzinfo is None:
        raise argparse.ArgumentTypeError(f"{text!r} has no UTC offset, add Z or +00:00")
    return moment


def parse_day(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO date: {text!r}") from None


def format_check(check, width):
    line = f"{check.feed:<{width}} {check.day} {check.day:%a} {check.status:<8}"
    if check.minutes_late > 0:
        line += f" +{check.minutes_late}m"
    if check.note:
        line += f" [{check.note}]"
    return line.rstrip()


def run_checks(arrivals, schedules, start, as_of):
    checks = []
    for schedule in schedules.values():
        feed_start = start
        if feed_start is None:
            days = [day for source, day in arrivals if source == schedule.name]
            feed_start = min(days) if days else as_of.astimezone(schedule.timezone).date()
        checks.extend(check_days(schedule, arrivals, feed_start, as_of))
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="data/arrivals.csv")
    parser.add_argument("--config", default="config/feeds.toml")
    parser.add_argument("--as-of", type=parse_as_of, default=None)
    parser.add_argument("--from", dest="start", type=parse_day, default=None)
    args = parser.parse_args(argv)

    if not os.path.exists(args.log):
        print(f"error: log file not found: {args.log}", file=sys.stderr)
        return 1

    as_of = args.as_of or datetime.now(UTC)
    arrivals = read_arrivals(args.log)
    schedules = load_schedules(args.config)
    width = max(len(name) for name in schedules)

    for check in run_checks(arrivals, schedules, args.start, as_of):
        print(format_check(check, width))
    return 0


if __name__ == "__main__":
    sys.exit(main())
