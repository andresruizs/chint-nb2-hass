"""Tests for the schedules that the gateway runs by itself."""

from collections.abc import Generator
from datetime import UTC, datetime, time, timedelta, timezone
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigSubentryData,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.chint_nb2.const import CONF_SERIAL, DOMAIN
from custom_components.chint_nb2.gateway import Command, Rule, Schedule, plan_rules

from .fake_gateway import GATEWAY, SINGLE_PHASE, THREE_PHASE, FakeGateway

MADRID = ZoneInfo("Europe/Madrid")
CHINA = timezone(timedelta(hours=8))
WINTER = timezone(timedelta(hours=1))
EVERY_DAY = frozenset(range(7))
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

ISSUE = f"schedules_not_saved_{SINGLE_PHASE}"
OFF: dict[str, Any] = {
    "breaker": SINGLE_PHASE,
    "action": "turn_off",
    "time": "23:30",
    "weekdays": DAYS,
    "enabled": True,
}
ON = {**OFF, "action": "turn_on", "time": "07:00"}


class Clock:
    """Time that the integration sees. The timers of the event loop keep running."""

    def __init__(self) -> None:
        """Start on a Wednesday without clock changes in sight."""
        self.now = datetime(2026, 12, 2, 12, tzinfo=UTC)

    def utcnow(self) -> datetime:
        """Return the time."""
        return self.now


@pytest.fixture(autouse=True)
def clock() -> Generator[Clock]:
    """Set the time."""
    clock = Clock()
    with patch("custom_components.chint_nb2.coordinator.dt_util.utcnow", clock.utcnow):
        yield clock


async def poll(hass: HomeAssistant, clock: Clock, seconds: float = 31) -> None:
    """Run the next periodic update."""
    clock.now += timedelta(seconds=seconds)
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)


async def set_up(hass: HomeAssistant, *schedules: dict[str, Any]) -> MockConfigEntry:
    """Set up the integration with some schedules."""
    await hass.config.async_set_time_zone("Europe/Madrid")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SMG 000001",
        unique_id=GATEWAY,
        data={CONF_SERIAL: GATEWAY},
        subentries_data=[
            ConfigSubentryData(
                data=data, subentry_type="schedule", title="", unique_id=None
            )
            for data in schedules
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def crons(gateway: FakeGateway, serial: str = SINGLE_PHASE) -> dict[str, int]:
    """Return the schedules that the gateway has."""
    result = {}
    for act in gateway.rules.get(serial, []):
        # Nothing but the command, as unlocking would close a locked circuit.
        (point,) = act["points"]
        assert point["k"] == "Ctrl"
        result[act["cron"]] = point["v"]
    return result


def plan(
    *schedules: Schedule, now: str, gateway: timezone = WINTER
) -> tuple[Rule, ...]:
    """Return the rules of some schedules."""
    return plan_rules(schedules, MADRID, gateway, datetime.fromisoformat(now))


def test_daily() -> None:
    """A daily schedule does not expire."""
    schedule = Schedule(Command.CLOSE, time(7, 5), EVERY_DAY)
    now = "2026-12-02T12:00:00+00:00"
    assert plan(schedule, now=now) == (Rule("0 5 7 * * ?", Command.CLOSE),)
    assert plan(schedule, now=now, gateway=CHINA) == (
        Rule("0 5 14 * * ?", Command.CLOSE),
    )


def test_days_of_the_week() -> None:
    """The gateway gets the days of the month, as it ignores the ones of the week."""
    schedule = Schedule(Command.OPEN, time(20, 0), frozenset({4, 5}))
    now = "2026-12-02T12:00:00+00:00"
    assert plan(schedule, now=now) == (
        Rule("0 0 20 4,5,11,12,18,19,25,26 * ?", Command.OPEN),
    )
    # It is already the next day in China.
    assert plan(schedule, now=now, gateway=CHINA) == (
        Rule("0 0 3 5,6,12,13,19,20,26,27 * ?", Command.OPEN),
    )


def test_clock_change() -> None:
    """The gateway has no summer time, so it gets both hours."""
    schedule = Schedule(Command.CLOSE, time(7, 0), EVERY_DAY)
    first, second = plan(schedule, now="2027-03-20T12:00:00+00:00")
    assert first.cron == "0 0 7 20,21,22,23,24,25,26,27 * ?"
    assert second.cron.startswith("0 0 6 1,2,3,4,")
    assert second.cron.endswith(",16,28,29,30,31 * ?")


def test_time_skipped_by_the_clock_change() -> None:
    """A time that does not exist runs an hour later on the clock."""
    schedule = Schedule(Command.CLOSE, time(2, 30), frozenset({6}))
    rules = plan(schedule, now="2027-03-28T00:00:00+00:00")
    assert Rule("0 30 2 28 * ?", Command.CLOSE) in rules


def test_limits_of_the_gateway() -> None:
    """All the schedules fit, with fewer days if the clock is about to change."""
    schedules = [
        Schedule(Command.CLOSE, time(hour, 59), frozenset(range(6)))
        for hour in range(10, 20)
    ]
    for start in range(365):
        now = datetime(2027, 1, 1, 12, tzinfo=UTC) + timedelta(days=start)
        for zone in (WINTER, CHINA):
            rules = plan_rules(schedules, MADRID, zone, now)
            assert len(rules) <= 10
            assert all(len(rule.cron) <= 98 for rule in rules)
            if now.astimezone(MADRID).weekday() != 6:
                assert len(rules) == 10


def test_every_run_is_planned() -> None:
    """Each run of the next day is in the rules, whatever the date."""
    schedule = Schedule(Command.CLOSE, time(7, 0), frozenset({0, 2, 6}))
    for start in range(365):
        now = datetime(2027, 1, 1, 12, tzinfo=UTC) + timedelta(days=start)
        tomorrow = now.date() + timedelta(days=1)
        run = datetime.combine(tomorrow, time(7), MADRID).astimezone(CHINA)
        planned = any(
            f"0 {run.minute} {run.hour}" == rule.cron.rsplit(" ", 3)[0]
            and str(run.day) in rule.cron.split(" ")[3].split(",")
            for rule in plan(schedule, now=now.isoformat(), gateway=CHINA)
        )
        assert planned is (tomorrow.weekday() in schedule.weekdays)


async def test_schedules_are_saved(
    hass: HomeAssistant,
    gateway: FakeGateway,
    clock: Clock,
) -> None:
    """The gateway gets the active schedules once, and only of their breakers."""
    foreign = [{"id": 1, "cron": "0 0 0 * * ?", "points": [{"k": "Ctrl", "v": 1}]}]
    gateway.rules = {THREE_PHASE: foreign, SINGLE_PHASE: foreign}
    entry = await set_up(hass, OFF, ON, {**ON, "time": "09:00", "enabled": False})
    assert crons(gateway) == {"0 30 23 * * ?": 1, "0 0 7 * * ?": 2}
    assert gateway.rules[THREE_PHASE] == foreign

    gateway.rule_requests.clear()
    await poll(hass, clock)
    await poll(hass, clock, 86400)
    assert gateway.rule_requests == []

    # They are kept while Home Assistant is not running.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert len(crons(gateway)) == 2
    assert gateway.rule_requests == []


async def test_renewal(hass: HomeAssistant, gateway: FakeGateway, clock: Clock) -> None:
    """Weekly schedules are renewed, but not at the time they run."""
    await set_up(hass, {**OFF, "time": "00:01", "weekdays": ["wed", "thu"]})
    assert crons(gateway) == {"0 1 0 2,3,9,10,16,17,23,24 * ?": 1}

    clock.now = datetime(2026, 12, 2, 23, 0, 9, tzinfo=UTC)  # Thursday, 00:00:10
    await poll(hass, clock, 1)
    assert crons(gateway) == {"0 1 0 2,3,9,10,16,17,23,24 * ?": 1}
    await poll(hass, clock, 240)
    assert crons(gateway) == {"0 1 0 3,9,10,16,17,23,24,30 * ?": 1}


async def test_deleted_schedules(
    hass: HomeAssistant, gateway: FakeGateway, clock: Clock
) -> None:
    """A schedule deleted while the gateway does not answer is not left behind."""
    entry = await set_up(hass, OFF)
    gateway.silent = True
    (subentry_id,) = entry.subentries
    hass.config_entries.async_remove_subentry(entry, subentry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert crons(gateway)
    assert await hass.config_entries.async_unload(entry.entry_id)

    gateway.silent = False
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert gateway.rules == {}

    gateway.rule_requests.clear()
    await poll(hass, clock)
    assert gateway.rule_requests == []


@pytest.mark.parametrize("answers", [True, False])
async def test_remove_gateway(
    hass: HomeAssistant,
    gateway: FakeGateway,
    caplog: pytest.LogCaptureFixture,
    answers: bool,
) -> None:
    """The gateway does not keep the schedules when it is removed."""
    entry = await set_up(hass, OFF)
    gateway.silent = not answers
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert (gateway.rules == {}) is answers
    assert ("may keep running its schedules" in caplog.text) is not answers


@pytest.mark.parametrize(
    "values",
    [
        {"swStat": 0, "EventR": 5, "EventT": "2026-12-02 10:00:00"},  # Leakage
        {"swStat": 0, "error": 5},
    ],
)
async def test_tripped_breaker_is_not_closed(
    hass: HomeAssistant,
    gateway: FakeGateway,
    clock: Clock,
    values: dict[str, Any],
) -> None:
    """Somebody has to check the circuit before the gateway closes it."""
    await set_up(hass, OFF, ON)
    gateway.report(SINGLE_PHASE, **values)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert crons(gateway) == {"0 30 23 * * ?": 1}

    gateway.report(SINGLE_PHASE, swStat=1, error=0)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert crons(gateway) == {"0 30 23 * * ?": 1, "0 0 7 * * ?": 2}


async def test_locked_breaker_is_not_closed(
    hass: HomeAssistant, gateway: FakeGateway, clock: Clock
) -> None:
    """The gateway does not try to close a breaker locked for maintenance."""
    await set_up(hass, ON)
    gateway.breakers[SINGLE_PHASE].update(swStat=0, RemoteLock=1)
    await poll(hass, clock)
    assert gateway.rules == {}
    gateway.breakers[SINGLE_PHASE].update(RemoteLock=0)
    await poll(hass, clock)
    assert crons(gateway) == {"0 0 7 * * ?": 2}


async def test_issue(
    hass: HomeAssistant,
    gateway: FakeGateway,
    issue_registry: ir.IssueRegistry,
    clock: Clock,
) -> None:
    """The user is told if the gateway does not confirm the schedules."""
    gateway.keeps_rules = False
    entry = await set_up(hass, OFF)
    issue = issue_registry.async_get_issue(DOMAIN, ISSUE)
    assert issue.translation_placeholders == {"name": "NB2 000009"}

    gateway.keeps_rules = True
    with patch.object(gateway, "_rule", return_value="rule did duplicate"):
        await poll(hass, clock)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE)

    await poll(hass, clock)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE) is None
    assert crons(gateway) == {"0 30 23 * * ?": 1}

    gateway.keeps_rules = False
    (subentry_id,) = entry.subentries
    hass.config_entries.async_remove_subentry(entry, subentry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE) is None


async def test_search(
    hass: HomeAssistant,
    gateway: FakeGateway,
    issue_registry: ir.IssueRegistry,
    clock: Clock,
) -> None:
    """Nothing is written during a search, and everything after it."""
    entry = await set_up(hass, OFF)
    issue = (DOMAIN, f"no_breakers_{entry.entry_id}")
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.smg_000001_search_for_breakers"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert gateway.searches == 1

    registered, gateway.registered = gateway.registered, []
    gateway.rules.clear()
    gateway.rule_requests.clear()
    await poll(hass, clock)
    assert issue_registry.async_get_issue(*issue) is None
    gateway.registered = registered
    await poll(hass, clock)
    assert gateway.rule_requests == []

    await poll(hass, clock, 180)
    assert crons(gateway) == {"0 30 23 * * ?": 1}

    gateway.registered = []
    await poll(hass, clock)
    assert issue_registry.async_get_issue(*issue)


async def test_flow(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """A schedule can be added, changed and paused."""
    entry = await set_up(hass)
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "schedule"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    data = {**ON, "time": "7:00:45"}
    result = await flows.async_configure(result["flow_id"], {**data, "weekdays": []})
    assert result["errors"] == {"weekdays": "no_weekdays"}
    result = await flows.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "NB2 000009: ON 07:00"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert crons(gateway) == {"0 0 7 * * ?": 2}

    (subentry_id,) = entry.subentries
    for change, expected in (
        ({"action": "turn_off", "time": "08:00:00"}, {"0 0 8 * * ?": 1}),
        ({"enabled": False}, {}),
    ):
        result = await flows.async_init(
            (entry.entry_id, "schedule"),
            context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id},
        )
        result = await flows.async_configure(result["flow_id"], {**data, **change})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done(wait_background_tasks=True)
        assert crons(gateway) == expected


async def test_flow_limits(hass: HomeAssistant, gateway: FakeGateway) -> None:
    """The gateway does not take more schedules than it can run."""
    entry = await set_up(
        hass, *({**OFF, "time": f"{hour:02}:00"} for hour in range(10))
    )
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "schedule"), context={"source": SOURCE_USER}
    )
    result = await flows.async_configure(result["flow_id"], ON)
    assert result["errors"] == {"base": "too_many_schedules"}
    result = await flows.async_configure(
        result["flow_id"], {**ON, "breaker": THREE_PHASE}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_flow_aborts(
    hass: HomeAssistant, gateway: FakeGateway, clock: Clock
) -> None:
    """The breakers have to be known."""
    entry = await set_up(hass)
    flows = hass.config_entries.subentries
    context = {"source": SOURCE_USER}
    gateway.registered = []
    await poll(hass, clock)
    result = await flows.async_init((entry.entry_id, "schedule"), context=context)
    assert result["reason"] == "no_breakers"
    assert await hass.config_entries.async_unload(entry.entry_id)
    result = await flows.async_init((entry.entry_id, "schedule"), context=context)
    assert result["reason"] == "entry_not_loaded"
