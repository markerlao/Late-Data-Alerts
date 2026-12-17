from datetime import date

import pytest

from feeds.calendars import BusinessCalendar


@pytest.mark.parametrize(
    "name, day, is_open",
    [
        ("TARGET", date(2026, 12, 25), False),
        ("TARGET", date(2026, 4, 6), False),
        ("TARGET", date(2026, 5, 1), False),
        ("TARGET", date(2026, 12, 24), True),
        ("US", date(2026, 7, 3), False),
        ("US", date(2026, 11, 26), False),
        ("US", date(2026, 10, 12), True),
        ("US", date(2026, 4, 6), True),
        ("SG", date(2026, 11, 9), False),
        ("SG", date(2026, 2, 17), False),
        ("SG", date(2026, 4, 6), True),
        ("TARGET", date(2026, 12, 19), False),
        ("US", date(2026, 12, 20), False),
        ("SG", date(2026, 12, 19), False),
    ],
)
def test_is_business_day(name, day, is_open):
    assert BusinessCalendar(name).is_business_day(day) is is_open


def test_closed_reason():
    calendar = BusinessCalendar("TARGET")
    assert calendar.closed_reason(date(2026, 12, 19)) == "weekend"
    assert "Christmas" in calendar.closed_reason(date(2026, 12, 25))
    assert calendar.closed_reason(date(2026, 12, 24)) is None


def test_unknown_calendar():
    with pytest.raises(ValueError, match="MARS"):
        BusinessCalendar("MARS")
