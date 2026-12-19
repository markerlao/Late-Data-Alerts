# Turns ranked alerts into notices, once per feed-day unless it gets worse.
import argparse
import json
import os
import sys
from datetime import UTC, datetime

from feeds import poller
from feeds.detector import parse_as_of, parse_day, read_arrivals, run_checks
from feeds.schedule import load_schedules
from feeds.severity import LEVELS, SeverityRanker, describe_late

# page = page the owner now, channel = post in the alerts channel, digest = daily digest
ROUTES = {"critical": "page", "high": "page", "medium": "channel", "low": "digest"}
DEFAULT_OWNER = "data-alerts"


class Notice:
    def __init__(self, alert, kind, destination, owner):
        self.alert = alert
        self.kind = kind
        self.destination = destination
        self.owner = owner


def dedup_key(alert):
    return f"{alert.check.feed}|{alert.check.day.isoformat()}"


# keeps every key forever, one per bad feed-day, so the file stays small. prune old days if it ever isn't
class AlertDeduper:
    def __init__(self, sent=None):
        self.sent = dict(sent) if sent else {}

    def decide(self, alert):
        key = dedup_key(alert)
        prev = self.sent.get(key)
        if prev is None:
            kind = "new"
        elif LEVELS.index(alert.level) > LEVELS.index(prev):
            kind = "escalated"
        else:
            # same day only fires again if it gets worse, so a missing day
            # that later shows up late doesn't fire twice
            return None
        self.sent[key] = alert.level
        return kind

    @classmethod
    def load(cls, path):
        if not os.path.exists(path):
            return cls()
        with open(path) as f:
            return cls(json.load(f))

    def save(self, path):
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(path, "w") as f:
            json.dump(self.sent, f, indent=2, sort_keys=True)


class AlertRouter:
    def __init__(self, schedules):
        self.schedules = schedules

    def route(self, alert, kind):
        schedule = self.schedules[alert.check.feed]
        owner = schedule.owner or DEFAULT_OWNER
        return Notice(alert, kind, ROUTES[alert.level], owner)


def process(alerts, deduper, router):
    notices = []
    for alert in alerts:
        # dedupe here, otherwise one late file fires 3 alerts
        kind = deduper.decide(alert)
        if kind is not None:
            notices.append(router.route(alert, kind))
    return notices


def format_message(notice, schedule):
    alert = notice.alert
    check = alert.check
    head = f"[{alert.level.upper()}] {check.feed} {check.day}"

    if check.status == "missing":
        late = describe_late(check.minutes_late).removesuffix(" late")
        status = f"still missing, {late} past {schedule.expected_by:%H:%M} {schedule.timezone.key}"
    elif check.status == "late":
        status = f"arrived {describe_late(check.minutes_late)}"
    else:
        status = "arrived after the cutoff, no publish time"

    message = f"{head} {status}"
    if notice.kind == "escalated":
        message = "(escalated) " + message
    if notice.destination == "page":
        message += f" | paging @{notice.owner}"
    else:
        message += f" | owner @{notice.owner}"
    if alert.consumers:
        message += f" | blocks {', '.join(alert.consumers)}"
    return message


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="data/arrivals.csv")
    parser.add_argument("--config", default="config/feeds.toml")
    parser.add_argument("--state", default="alert_state.json")
    parser.add_argument("--as-of", type=parse_as_of, default=None)
    parser.add_argument("--from", dest="start", type=parse_day, default=None)
    parser.add_argument("--poll", action="store_true")
    args = parser.parse_args(argv)

    if args.poll and args.as_of is not None:
        parser.error("--poll checks the feed now, so it can't be combined with --as-of")

    # the log alone lags the feed by hours, so poll right before checking
    # or every on-time day looks missing
    if args.poll and poller.main(["--log", args.log]) != 0:
        print("warning: poll failed, checking with the log as it is", file=sys.stderr)

    if not os.path.exists(args.log):
        print(f"error: log file not found: {args.log}", file=sys.stderr)
        return 1

    as_of = args.as_of or datetime.now(UTC)
    arrivals = read_arrivals(args.log)
    schedules = load_schedules(args.config)

    checks = run_checks(arrivals, schedules, args.start, as_of)
    alerts = SeverityRanker(schedules).rank(checks)
    deduper = AlertDeduper.load(args.state)
    notices = process(alerts, deduper, AlertRouter(schedules))
    deduper.save(args.state)

    if not notices:
        print("no new alerts")
    for notice in notices:
        message = format_message(notice, schedules[notice.alert.check.feed])
        print(f"{notice.destination:<8} {message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
