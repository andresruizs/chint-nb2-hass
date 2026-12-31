"""Schedules that the gateway runs by itself.

Checked with firmware V1.5.3: the gateway respects the day of the month, ignores the
day of the week and never runs a rule with a month. So it is given the days of the
next weeks, which have to be renewed.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from typing import Final

from .const import Command

MAX_RULES_PER_BREAKER: Final = 10

# Days to plan. No day of the month repeats within 28 days. The shorter ones are for
# when the rules do not fit, as a clock change in between doubles them.
_WINDOWS: Final = (28, 14, 7, 3, 1)
_DAYS_IN_WEEK: Final = 7


@dataclass(frozen=True, slots=True)
class Schedule:
    """A command to run at a local time on some days of the week."""

    command: Command
    at: time
    weekdays: frozenset[int]
    """Days of the week, from 0 for Monday."""


@dataclass(frozen=True, slots=True)
class Rule:
    """A schedule as the gateway understands it."""

    cron: str
    command: Command


def plan_rules(
    schedules: Sequence[Schedule],
    time_zone: tzinfo,
    gateway_time_zone: tzinfo,
    now: datetime,
) -> tuple[Rule, ...]:
    """Return the rules for the days to come, starting today."""
    rules: list[Rule] = []
    for days in _WINDOWS:
        rules = [
            Rule(cron, schedule.command)
            for schedule in schedules
            for cron in _crons(schedule, time_zone, gateway_time_zone, now, days)
        ]
        if len(rules) <= MAX_RULES_PER_BREAKER:
            break
    return tuple(rules[:MAX_RULES_PER_BREAKER])


def runs_near(
    schedules: Iterable[Schedule], time_zone: tzinfo, now: datetime, margin: timedelta
) -> bool:
    """Return if a schedule has just run or is about to."""
    return any(
        abs(at - now) <= margin
        for schedule in schedules
        for at in _runs(schedule, time_zone, now, 1)
    )


def _runs(
    schedule: Schedule, time_zone: tzinfo, now: datetime, days: int
) -> Iterable[datetime]:
    """Return when a schedule runs, with a day to spare on each side."""
    today = now.astimezone(time_zone).date()
    for offset in range(-1, days + 1):
        day = today + timedelta(days=offset)
        if day.weekday() in schedule.weekdays:
            yield datetime.combine(day, schedule.at, time_zone)


def _crons(
    schedule: Schedule,
    time_zone: tzinfo,
    gateway_time_zone: tzinfo,
    now: datetime,
    days: int,
) -> list[str]:
    """Return the cron expressions of a schedule, in the time of the gateway."""
    first = now.astimezone(gateway_time_zone).date()
    last = first + timedelta(days=days - 1)
    dates: defaultdict[time, list[int]] = defaultdict(list)
    for run in _runs(schedule, time_zone, now, days):
        at = run.astimezone(gateway_time_zone)
        if first <= at.date() <= last:
            dates[at.time()].append(at.day)
    # Without a clock change in sight, a daily schedule does not need to be renewed.
    if len(schedule.weekdays) == _DAYS_IN_WEEK and len(dates) == 1:
        return [f"0 {at.minute} {at.hour} * * ?" for at in dates]
    return [
        f"0 {at.minute} {at.hour} {','.join(map(str, sorted(month_days)))} * ?"
        for at, month_days in dates.items()
    ]
