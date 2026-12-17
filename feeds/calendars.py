# Business day calendars, so closed days don't count as missing data.
import holidays

CALENDARS = ["TARGET", "US", "SG"]


class BusinessCalendar:
    def __init__(self, name):
        if name not in CALENDARS:
            raise ValueError(f"unknown calendar {name!r}, use one of {CALENDARS}")
        self.name = name
        if name == "TARGET":
            self.holidays = holidays.financial_holidays("ECB")
        elif name == "US":
            # market holidays, so Good Friday is off but Columbus Day isn't
            self.holidays = holidays.financial_holidays("NYSE")
        else:
            self.holidays = holidays.country_holidays("SG")

    def closed_reason(self, day):
        if day.weekday() >= 5:
            return "weekend"
        return self.holidays.get(day)

    def is_business_day(self, day):
        return self.closed_reason(day) is None
