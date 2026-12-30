"""Bikram Sambat (BS) year for encounter numbers."""

import datetime as dt
from zoneinfo import ZoneInfo

import nepali_datetime

NEPAL = ZoneInfo("Asia/Kathmandu")


def bs_year(when: dt.datetime | dt.date) -> int:
    """BS year of a moment (taken in Nepal time) or a date."""
    if isinstance(when, dt.datetime):
        when = when.astimezone(NEPAL).date()
    return nepali_datetime.date.from_datetime_date(when).year