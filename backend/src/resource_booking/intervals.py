"""Turn locally entered booking dates and times into a half-open UTC interval."""

import re

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

_DATE = re.compile(r'([0-9]{1,2})\.([0-9]{1,2})(?:\.([0-9]{4}|[0-9]{2})?)?')
_TIME = re.compile(r'([0-9]{2}):([0-9]{2})')


class LocalInterval(BaseModel):
    """Form input of a booking interval, local to the resource timezone. An empty string means missing."""

    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

    start_date: str
    end_date: str
    start_time: str
    end_time: str
    all_day: bool
    open_end: bool

    def resolve(self, zone: str) -> tuple[int, int, Literal['timed', 'open', 'all_day']]:
        """Return start and exclusive end in UTC epoch seconds plus the interval kind.

        Invalid input raises a 422 whose detail maps the offending field to an error code.
        Whether the start lies in the future is for the caller to decide.
        """
        tz = ZoneInfo(zone)
        year = datetime.now(tz).year
        start_day = _parse_date('start_date', self.start_date, year)
        end_day = _parse_date('end_date', self.end_date, year) if self.end_date else start_day

        kind: Literal['timed', 'open', 'all_day']
        if self.all_day:
            kind = 'all_day'
            start = _day_start(start_day, tz)
        else:
            start = _explicit('start_time', start_day, self.start_time, tz)
            kind = 'open' if self.open_end or self.end_time in ('', '23:59') else 'timed'

        if kind == 'timed':
            end = _explicit('end_time', end_day, self.end_time, tz)
        else:
            end = _day_start(end_day + timedelta(days=1), tz)

        if end <= start:
            raise HTTPException(422, {'end_date' if end_day < start_day else 'end_time': 'order'})
        return start, end, kind


def _parse_date(field: str, value: str, current_year: int) -> date:
    if match := _DATE.fullmatch(value):
        day, month, year_text = match.groups()
        year = current_year
        if year_text:
            year = int(year_text) + (2000 if len(year_text) == 2 else 0)
        # the outermost years are excluded so neither the next day nor the UTC offset can overflow
        if 1 < year < 9999:
            try:
                return date(year, int(month), int(day))
            except ValueError:
                pass
    raise HTTPException(422, {field: 'date'})


def _day_start(day: date, tz: ZoneInfo) -> int:
    # fold=0 yields the first instant of the day, also where a DST change skips or repeats midnight
    return int(datetime.combine(day, time(), tz).timestamp())


def _explicit(field: str, day: date, value: str, tz: ZoneInfo) -> int:
    match = _TIME.fullmatch(value)
    if not match:
        raise HTTPException(422, {field: 'time'})
    try:
        local = datetime.combine(day, time(int(match[1]), int(match[2])), tz)
    except ValueError:
        raise HTTPException(422, {field: 'time'}) from None
    before, after = local.utcoffset(), local.replace(fold=1).utcoffset()
    assert before is not None and after is not None
    if before != after:
        # PEP 495: the offset shrinks across a repeated hour and grows across a skipped one
        raise HTTPException(422, {field: 'ambiguous' if before > after else 'nonexistent'})
    return int(local.astimezone(UTC).timestamp())
