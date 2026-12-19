# Makes a fake arrival log plus the true answers, to grade the detector against.
import argparse
import csv
import os
import random
import sys
from datetime import UTC, date, timedelta

from feeds.calendars import BusinessCalendar
from feeds.poller import COLUMNS
from feeds.schedule import load_schedules

OUTCOMES = [("on_time", 80), ("slow", 6), ("late", 8), ("missing", 3), ("no_header", 3)]
ARRIVAL_COLUMNS = COLUMNS
INCIDENT_COLUMNS = [
    "feed",
    "data_date",
    "outcome",
    "truth",
    "published_utc",
    "minutes_after_cutoff",
]
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class IncidentSimulator:
    def __init__(self, schedules, seed):
        self.schedules = schedules
        self.random = random.Random(seed)

    def publish_time(self, schedule, day, outcome):
        expected = schedule.expected_at(day)
        cutoff = schedule.late_at(day)

        if outcome == "missing":
            return None
        if outcome == "no_header":
            if self.random.random() < 0.7:
                outcome = "on_time"
            else:
                outcome = "late"

        if outcome == "on_time":
            moment = expected - timedelta(minutes=self.random.randint(1, 20))
        elif outcome == "slow":
            gap = int((cutoff - expected).total_seconds() // 60)
            moment = expected + timedelta(minutes=self.random.randint(1, gap - 1))
        else:
            moment = cutoff + timedelta(minutes=self.random.randint(1, 600))
        return moment.astimezone(UTC)

    def generate(self, start, end):
        names = [name for name, weight in OUTCOMES]
        weights = [weight for name, weight in OUTCOMES]
        arrivals = []
        incidents = []

        for schedule in self.schedules.values():
            calendar = BusinessCalendar(schedule.calendar)
            day = start
            while day <= end:
                current = day
                day += timedelta(days=1)
                if not calendar.is_business_day(current):
                    continue

                outcome = self.random.choices(names, weights)[0]
                published = self.publish_time(schedule, current, outcome)
                cutoff = schedule.late_at(current).astimezone(UTC)

                # truth comes from the made-up publish time, not from the detector,
                # so it can grade the detector
                if published is None:
                    truth = "missing"
                elif published > cutoff:
                    truth = "late"
                else:
                    truth = "ok"

                minutes_after_cutoff = ""
                if truth == "late":
                    minutes_after_cutoff = int((published - cutoff).total_seconds() // 60)

                if published is not None:
                    # like the real poller, github runs the cron when it feels like it
                    delay = timedelta(minutes=self.random.randint(5, 600))
                    last_modified = published.strftime(TIME_FORMAT)
                    if outcome == "no_header":
                        last_modified = ""
                    arrivals.append(
                        {
                            "source": schedule.name,
                            "data_date": current.isoformat(),
                            "first_seen_utc": (published + delay).strftime(TIME_FORMAT),
                            "last_modified_utc": last_modified,
                        }
                    )

                published_text = ""
                if published is not None:
                    published_text = published.strftime(TIME_FORMAT)
                incidents.append(
                    {
                        "feed": schedule.name,
                        "data_date": current.isoformat(),
                        "outcome": outcome,
                        "truth": truth,
                        "published_utc": published_text,
                        "minutes_after_cutoff": minutes_after_cutoff,
                    }
                )
        return arrivals, incidents


def write_csv(path, columns, rows):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/sim_feeds.toml")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 2))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 18))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="sim")
    args = parser.parse_args(argv)

    schedules = load_schedules(args.config)
    arrivals, incidents = IncidentSimulator(schedules, args.seed).generate(args.start, args.end)

    arrivals_path = os.path.join(args.out, "arrivals.csv")
    incidents_path = os.path.join(args.out, "incidents.csv")
    write_csv(arrivals_path, ARRIVAL_COLUMNS, arrivals)
    write_csv(incidents_path, INCIDENT_COLUMNS, incidents)

    for truth in ["ok", "late", "missing"]:
        count = len([row for row in incidents if row["truth"] == truth])
        print(f"{truth} {count}")
    print(
        f"wrote {arrivals_path} ({len(arrivals)} rows) and {incidents_path} ({len(incidents)} rows)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
