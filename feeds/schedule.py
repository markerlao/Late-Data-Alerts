# Says when each feed's data is expected, read from config/feeds.toml.
import argparse
import sys
import tomllib
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from feeds.calendars import CALENDARS

REQUIRED = ["name", "calendar", "timezone", "expected_by", "late_after"]
OPTIONAL = ["consumers", "impact", "owner"]
IMPACTS = ["high", "normal", "low"]


def check_time(name, field, value):
    # config errors are all ValueError on purpose, so callers catch one thing
    if isinstance(value, str):
        raise ValueError(  # noqa: TRY004
            f"feed {name!r}: {field} is a string, drop the quotes so TOML reads it as a time"
        )
    if not isinstance(value, time):
        raise ValueError(f"feed {name!r}: {field} must be a time like 16:00:00")  # noqa: TRY004


class FeedSchedule:
    def __init__(
        self,
        name,
        calendar,
        timezone,
        expected_by,
        late_after,
        consumers=None,
        impact="normal",
        owner=None,
    ):
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"feed name must be a non-empty string, got {name!r}")
        if calendar not in CALENDARS:
            raise ValueError(
                f"feed {name!r}: unknown calendar {calendar!r}, use one of {CALENDARS}"
            )

        if not isinstance(timezone, str):
            raise ValueError(f"feed {name!r}: timezone must be a string, got {timezone!r}")  # noqa: TRY004
        try:
            zone = ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"feed {name!r}: unknown timezone {timezone!r}") from None

        check_time(name, "expected_by", expected_by)
        check_time(name, "late_after", late_after)
        if late_after <= expected_by:
            raise ValueError(f"feed {name!r}: late_after must be later than expected_by")

        if consumers is None:
            consumers = []
        if not isinstance(consumers, list):
            raise ValueError(f"feed {name!r}: consumers must be a list of names, got {consumers!r}")  # noqa: TRY004
        for consumer in consumers:
            if not isinstance(consumer, str) or not consumer.strip():
                raise ValueError(
                    f"feed {name!r}: consumers must be non-empty strings, got {consumer!r}"
                )

        if impact not in IMPACTS:
            raise ValueError(f"feed {name!r}: unknown impact {impact!r}, use one of {IMPACTS}")

        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            raise ValueError(f"feed {name!r}: owner must be a non-empty string, got {owner!r}")

        self.name = name
        self.calendar = calendar
        self.timezone = zone
        self.expected_by = expected_by
        self.late_after = late_after
        self.consumers = list(consumers)
        self.impact = impact
        self.owner = owner

    def expected_at(self, day):
        return datetime.combine(day, self.expected_by, tzinfo=self.timezone)

    def late_at(self, day):
        return datetime.combine(day, self.late_after, tzinfo=self.timezone)


def load_schedules(path):
    with open(path, "rb") as f:
        data = tomllib.load(f)

    entries = data.get("feed")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{path}: no [[feed]] entries found")

    schedules = {}
    for number, entry in enumerate(entries, start=1):
        label = entry.get("name", f"#{number}")
        for field in entry:
            if field not in REQUIRED and field not in OPTIONAL:
                raise ValueError(f"feed {label!r}: unknown field {field!r}")
        for field in REQUIRED:
            if field not in entry:
                raise ValueError(f"feed {label!r}: missing field {field!r}")

        schedule = FeedSchedule(**entry)
        if schedule.name in schedules:
            raise ValueError(f"duplicate feed name {schedule.name!r}")
        schedules[schedule.name] = schedule
    return schedules


def show(moment):
    local = moment.strftime("%H:%M %Z")
    utc = moment.astimezone(UTC).strftime("%H:%M")
    return f"{local} ({utc} UTC)"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/feeds.toml")
    parser.add_argument("--day", default=None)
    args = parser.parse_args(argv)

    if args.day is None:
        day = datetime.now(UTC).date()
    else:
        day = date.fromisoformat(args.day)

    for schedule in load_schedules(args.config).values():
        expected = show(schedule.expected_at(day))
        late = show(schedule.late_at(day))
        print(f"{schedule.name} {schedule.calendar} {day} expected {expected} late {late}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
