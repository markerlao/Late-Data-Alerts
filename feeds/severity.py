# Ranks late and missing feeds by how bad it is, so the worst one gets looked at first.
import argparse
import os
import sys
from datetime import UTC, datetime

from feeds.detector import parse_as_of, parse_day, read_arrivals, run_checks
from feeds.schedule import load_schedules

LEVELS = ["low", "medium", "high", "critical"]
SLOW_MINUTES = 60
VERY_LATE_MINUTES = 240

# missing is worse than late, nobody downstream has anything yet
STATUS_ORDER = {"missing": 0, "late": 1, "unknown": 2}


class Alert:
    def __init__(self, check, level, reasons, consumers):
        self.check = check
        self.level = level
        self.reasons = reasons
        self.consumers = consumers


def describe_late(minutes):
    if minutes < 60:
        return f"{minutes}m late"
    return f"{minutes // 60}h late"


class SeverityRanker:
    def __init__(self, schedules):
        self.schedules = schedules

    def assess(self, check):
        if check.status not in ("late", "missing", "unknown"):
            return None

        schedule = self.schedules[check.feed]
        consumers = list(schedule.consumers)

        # we don't know it was late at all, so impact doesn't bump it
        if check.status == "unknown":
            return Alert(check, "low", ["no publish time"], consumers)

        if check.minutes_late < SLOW_MINUTES:
            index = 0
        elif check.minutes_late < VERY_LATE_MINUTES:
            index = 1
        else:
            index = 2
        reasons = [describe_late(check.minutes_late)]

        if check.status == "missing":
            index += 1
            reasons.append("still missing")
        if schedule.impact == "high":
            index += 1
            reasons.append("high impact")
        elif schedule.impact == "low":
            index -= 1
            reasons.append("low impact")

        index = max(0, min(index, len(LEVELS) - 1))
        return Alert(check, LEVELS[index], reasons, consumers)

    def rank(self, checks):
        alerts = []
        for check in checks:
            alert = self.assess(check)
            if alert is not None:
                alerts.append(alert)
        alerts.sort(key=sort_key)
        return alerts


def sort_key(alert):
    check = alert.check
    # negatives so one ascending sort puts the worst first
    return (
        -LEVELS.index(alert.level),
        STATUS_ORDER[check.status],
        -check.minutes_late,
        -check.day.toordinal(),
        check.feed,
    )


def format_alert(alert, width):
    check = alert.check
    line = f"{alert.level:<8} {check.feed:<{width}} {check.day} {check.day:%a} {check.status:<8}"
    if check.minutes_late > 0:
        line += f" +{check.minutes_late}m"
    if alert.consumers:
        line += "  -> " + ", ".join(alert.consumers)
    else:
        line += "  -> nobody listed"
    line += "  (" + ", ".join(alert.reasons) + ")"
    return line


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

    checks = run_checks(arrivals, schedules, args.start, as_of)
    alerts = SeverityRanker(schedules).rank(checks)
    if not alerts:
        print("no alerts")
    for alert in alerts:
        print(format_alert(alert, width))
    return 0


if __name__ == "__main__":
    sys.exit(main())
