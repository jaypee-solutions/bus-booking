from datetime import datetime

import pytest
import time_machine

from fastapi import HTTPException
from pydantic import ValidationError

from resource_booking.intervals import LocalInterval


def interval(
    *,
    start_date: str = '10.06.2027',
    end_date: str = '',
    start_time: str = '10:00',
    end_time: str = '12:00',
    all_day: bool = False,
    open_end: bool = False,
) -> LocalInterval:
    return LocalInterval(
        start_date=start_date,
        end_date=end_date,
        start_time=start_time,
        end_time=end_time,
        all_day=all_day,
        open_end=open_end,
    )


def epoch(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp())


@pytest.mark.parametrize(
    ('booking', 'expected_start', 'expected_end', 'expected_kind'),
    [
        # explicit times are literal exclusive endpoints
        (interval(), '2027-06-10T10:00+02:00', '2027-06-10T12:00+02:00', 'timed'),
        # single digits, two-digit year and surrounding blanks are shorthand
        (
            interval(start_date=' 1.6.27 ', end_date='2.6.2027'),
            '2027-06-01T10:00+02:00',
            '2027-06-02T12:00+02:00',
            'timed',
        ),
        # a missing end time reaches the next midnight
        (interval(end_time=''), '2027-06-10T10:00+02:00', '2027-06-11T00:00+02:00', 'open'),
        # so does 23:59
        (interval(end_time='23:59'), '2027-06-10T10:00+02:00', '2027-06-11T00:00+02:00', 'open'),
        # an explicit open end overrides the end time
        (
            interval(end_date='12.06.2027', end_time='bad', open_end=True),
            '2027-06-10T10:00+02:00',
            '2027-06-13T00:00+02:00',
            'open',
        ),
        # all-day ignores times
        (
            interval(start_time='bad', end_time='', all_day=True, open_end=True),
            '2027-06-10T00:00+02:00',
            '2027-06-11T00:00+02:00',
            'all_day',
        ),
        # the spring-forward day has 23 hours
        (
            interval(start_date='28.03.2027', all_day=True),
            '2027-03-28T00:00+01:00',
            '2027-03-29T00:00+02:00',
            'all_day',
        ),
        # the fall-back day has 25 hours
        (
            interval(start_date='31.10.2027', all_day=True),
            '2027-10-31T00:00+02:00',
            '2027-11-01T00:00+01:00',
            'all_day',
        ),
        # the earliest and latest supported years do not overflow
        (
            interval(start_date='01.01.0002', all_day=True),
            '0002-01-01T00:00+00:53:28',
            '0002-01-02T00:00+00:53:28',
            'all_day',
        ),
        (interval(start_date='31.12.9998', end_time=''), '9998-12-31T10:00+01:00', '9999-01-01T00:00+01:00', 'open'),
    ],
)
def test__local_interval__resolve(
    booking: LocalInterval, expected_start: str, expected_end: str, expected_kind: str
) -> None:
    assert booking.resolve('Europe/Berlin') == (epoch(expected_start), epoch(expected_end), expected_kind)


@pytest.mark.parametrize(
    ('day', 'expected_start', 'expected_end'),
    [
        # midnight is skipped, so the day begins at 01:00
        ('05.09.2027', '2027-09-05T01:00-03:00', '2027-09-06T00:00-03:00'),
        # the preceding day ends where the skipped midnight would have been
        ('04.09.2027', '2027-09-04T00:00-04:00', '2027-09-05T01:00-03:00'),
    ],
)
def test__local_interval__resolve__skipped_midnight(day: str, expected_start: str, expected_end: str) -> None:
    assert interval(start_date=day, all_day=True).resolve('America/Santiago') == (
        epoch(expected_start),
        epoch(expected_end),
        'all_day',
    )


def test__local_interval__resolve__repeated_midnight() -> None:
    assert interval(start_date='07.11.2027', all_day=True).resolve('America/Havana') == (
        epoch('2027-11-07T00:00-04:00'),
        epoch('2027-11-08T00:00-05:00'),
        'all_day',
    )


@pytest.mark.parametrize('day', ['02.01', '02.01.', '2.1.'])
@time_machine.travel(datetime.fromisoformat('2026-12-31T23:30+00:00'), tick=False)
def test__local_interval__resolve__current_local_year(day: str) -> None:
    assert interval(start_date=day).resolve('Europe/Berlin') == (
        epoch('2027-01-02T10:00+01:00'),
        epoch('2027-01-02T12:00+01:00'),
        'timed',
    )


@pytest.mark.parametrize(
    ('booking', 'expected_detail'),
    [
        # the start date is required
        (interval(start_date=''), {'start_date': 'date'}),
        # ISO dates are not accepted
        (interval(start_date='2027-06-10'), {'start_date': 'date'}),
        # three-digit years are not shorthand
        (interval(start_date='10.06.202'), {'start_date': 'date'}),
        # no such calendar day
        (interval(start_date='29.02.2027'), {'start_date': 'date'}),
        # years at the edges of the calendar would overflow
        (interval(start_date='31.12.9999'), {'start_date': 'date'}),
        (interval(start_date='01.01.0001'), {'start_date': 'date'}),
        (interval(end_date='31.06.2027'), {'end_date': 'date'}),
        # a timed booking needs a start time
        (interval(start_time=''), {'start_time': 'time'}),
        (interval(start_time='9:00'), {'start_time': 'time'}),
        (interval(end_time='24:00'), {'end_time': 'time'}),
        # the repeated fall-back hour
        (interval(start_date='31.10.2027', start_time='02:30'), {'start_time': 'ambiguous'}),
        (interval(start_date='31.10.2027', start_time='01:00', end_time='02:00'), {'end_time': 'ambiguous'}),
        # the skipped spring-forward hour
        (interval(start_date='28.03.2027', start_time='02:00'), {'start_time': 'nonexistent'}),
        (interval(start_date='28.03.2027', start_time='01:00', end_time='02:59'), {'end_time': 'nonexistent'}),
        # the interval must be positive
        (interval(end_time='10:00'), {'end_time': 'order'}),
        (interval(end_date='09.06.2027'), {'end_date': 'order'}),
        (interval(end_date='09.06.2027', all_day=True), {'end_date': 'order'}),
    ],
)
def test__local_interval__resolve__rejects(booking: LocalInterval, expected_detail: dict[str, str]) -> None:
    with pytest.raises(HTTPException) as error:
        booking.resolve('Europe/Berlin')

    assert (error.value.status_code, error.value.detail) == (422, expected_detail)


@pytest.mark.parametrize(
    'override',
    [
        # booleans are not coerced
        {'all_day': 'true'},
        # unknown keys are refused
        {'timezone': 'UTC'},
    ],
)
def test__local_interval__strict(override: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        LocalInterval.model_validate(interval().model_dump() | override)
