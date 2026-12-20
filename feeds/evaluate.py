# Grades the alerting against what really happened, next to a plain "is the file there" cron.
import argparse
import csv
import sys
from datetime import UTC, datetime, timedelta

from feeds.calendars import BusinessCalendar
from feeds.detector import parse_day, read_arrivals, run_checks
from feeds.router import AlertDeduper, AlertRouter, process
from feeds.schedule import load_schedules
from feeds.severity import SeverityRanker
from feeds.simulate import write_csv

BAD = ("late", "missing")
OUT_COLUMNS = [
    "label",
    "mode",
    "system",
    "messages",
    "days_alerted",
    "bad_days",
    "caught",
    "day_precision",
    "recall",
    "message_precision",
    "noise_reduction",
]


def check_times(start, end):
    # same minute as the poller cron, one check an hour
    moment = datetime(start.year, start.month, start.day, 0, 17, tzinfo=UTC)
    last_day = end + timedelta(days=1)
    last = datetime(last_day.year, last_day.month, last_day.day, 23, 17, tzinfo=UTC)
    times = []
    while moment <= last:
        times.append(moment)
        moment += timedelta(hours=1)
    return times


def read_incident_truth(path):
    truth = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            truth[(row["feed"], parse_day(row["data_date"]))] = row["truth"]
    return truth


def derive_truth(arrivals, schedules, start, end):
    truth = {}
    for schedule in schedules.values():
        calendar = BusinessCalendar(schedule.calendar)
        day = start
        while day <= end:
            current = day
            day += timedelta(days=1)
            if not calendar.is_business_day(current):
                continue
            key = (schedule.name, current)
            if key not in arrivals:
                truth[key] = "missing"
                continue
            published_at = arrivals[key][0]
            # no Last-Modified means we can't know, so leave the day out
            if published_at is None:
                continue
            # this uses the server's publish time, not the detector
            if published_at > schedule.late_at(current).astimezone(UTC):
                truth[key] = "late"
            else:
                truth[key] = "ok"
    return truth


def with_poll_first(arrivals):
    copy = {}
    for key, (published_at, first_seen_at) in arrivals.items():
        if published_at is not None:
            first_seen_at = published_at
        copy[key] = (published_at, first_seen_at)
    return copy


class ToolReplay:
    def __init__(self, schedules, start, end):
        self.schedules = schedules
        self.start = start
        self.end = end

    def run(self, arrivals, times):
        # one deduper and router for the whole replay, like the state file between cron runs
        deduper = AlertDeduper()
        router = AlertRouter(self.schedules)
        ranker = SeverityRanker(self.schedules)
        messages = []
        for as_of in times:
            checks = run_checks(arrivals, self.schedules, self.start, as_of)
            checks = [check for check in checks if check.day <= self.end]
            notices = process(ranker.rank(checks), deduper, router)
            for notice in notices:
                check = notice.alert.check
                messages.append((check.feed, check.day))
        return messages


class NaiveReplay:
    def __init__(self, schedules, start, end):
        self.schedules = schedules
        self.start = start
        self.end = end

    def run(self, arrivals, times):
        # the baseline people actually write: no slack, no dedup, no holiday calendar
        messages = []
        for as_of in times:
            for schedule in self.schedules.values():
                today = as_of.astimezone(schedule.timezone).date()
                if today.weekday() >= 5:
                    continue
                if today < self.start or today > self.end:
                    continue
                if as_of <= schedule.expected_at(today):
                    continue
                row = arrivals.get((schedule.name, today))
                if row is not None and row[1] <= as_of:
                    continue
                messages.append((schedule.name, today))
        return messages


def ratio(top, bottom):
    if bottom == 0:
        return None
    return top / bottom


class Scorecard:
    def __init__(self, messages, truth):
        self.messages = len(messages)
        alerted = set(messages)
        bad = set()
        for key, answer in truth.items():
            if answer in BAD:
                bad.add(key)

        self.days_alerted = len(alerted)
        self.bad_days = len(bad)
        self.caught = len(alerted & bad)

        on_bad = 0
        for key in messages:
            if key in bad:
                on_bad += 1

        self.day_precision = ratio(self.caught, self.days_alerted)
        self.recall = ratio(self.caught, self.bad_days)
        self.message_precision = ratio(on_bad, self.messages)


def noise_reduction(tool_messages, naive_messages):
    if naive_messages == 0:
        return None
    return 1 - tool_messages / naive_messages


def percent(value):
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def rounded(value):
    if value is None:
        return ""
    return round(value, 4)


def evaluate(arrivals, schedules, truth, start, end):
    times = check_times(start, end)
    tool = ToolReplay(schedules, start, end)
    naive = NaiveReplay(schedules, start, end)
    modes = [("log_only", arrivals), ("poll_first", with_poll_first(arrivals))]

    results = []
    for mode, log in modes:
        tool_card = Scorecard(tool.run(log, times), truth)
        naive_card = Scorecard(naive.run(log, times), truth)
        reduction = noise_reduction(tool_card.messages, naive_card.messages)
        results.append((mode, "tool", tool_card, reduction))
        results.append((mode, "naive", naive_card, None))
    return results


def table_lines(results):
    header = (
        f"{'mode':<11}{'system':<7}{'messages':>9}{'days_alerted':>13}{'bad_days':>9}"
        f"{'caught':>7}{'day_prec':>10}{'recall':>8}{'msg_prec':>10}"
    )
    lines = [header]
    for mode, system, card, reduction in results:
        lines.append(
            f"{mode:<11}{system:<7}{card.messages:>9}{card.days_alerted:>13}{card.bad_days:>9}"
            f"{card.caught:>7}{percent(card.day_precision):>10}{percent(card.recall):>8}"
            f"{percent(card.message_precision):>10}"
        )
    for mode, system, card, reduction in results:
        if system == "tool":
            lines.append(f"noise reduction {mode}: {percent(reduction)}")
    return lines


def csv_rows(label, results):
    rows = []
    for mode, system, card, reduction in results:
        rows.append(
            {
                "label": label,
                "mode": mode,
                "system": system,
                "messages": card.messages,
                "days_alerted": card.days_alerted,
                "bad_days": card.bad_days,
                "caught": card.caught,
                "day_precision": rounded(card.day_precision),
                "recall": rounded(card.recall),
                "message_precision": rounded(card.message_precision),
                "noise_reduction": rounded(reduction),
            }
        )
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--incidents", default=None)
    parser.add_argument("--start", type=parse_day, required=True)
    parser.add_argument("--end", type=parse_day, required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--label", default="eval")
    args = parser.parse_args(argv)

    arrivals = read_arrivals(args.log)
    schedules = load_schedules(args.config)
    if args.incidents:
        truth = read_incident_truth(args.incidents)
    else:
        truth = derive_truth(arrivals, schedules, args.start, args.end)

    counts = {"ok": 0, "late": 0, "missing": 0}
    for answer in truth.values():
        counts[answer] += 1
    print(f"truth: ok {counts['ok']}, late {counts['late']}, missing {counts['missing']}")

    results = evaluate(arrivals, schedules, truth, args.start, args.end)
    for line in table_lines(results):
        print(line)

    if args.out:
        write_csv(args.out, OUT_COLUMNS, csv_rows(args.label, results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
