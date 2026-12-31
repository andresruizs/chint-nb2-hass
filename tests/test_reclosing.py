"""Tests for the automatic reclosing."""

from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

from custom_components.chint_nb2.const import DOMAIN
from custom_components.chint_nb2.gateway import Breaker, DeviceUpdate
from custom_components.chint_nb2.reclosing import Recloser, Step

from .fake_gateway import SINGLE_PHASE, THREE_PHASE, FakeGateway

SWITCH = "switch.nb2_000109"
RECLOSE = "switch.nb2_000109_automatic_reclosing"
ISSUE = f"reclosing_stopped_{THREE_PHASE}"
START = datetime(2026, 12, 30, tzinfo=dt_util.UTC)

OVERLOAD = {"swStat": 0, "error": 4, "ChangeR": 6}


async def call(hass: HomeAssistant, service: str, entity: str) -> None:
    """Call an action of a switch."""
    await hass.services.async_call(
        "switch", service, {"entity_id": entity}, blocking=True
    )


async def trip(hass: HomeAssistant, gateway: FakeGateway, **values: Any) -> None:
    """Make the breaker trip."""
    gateway.report(THREE_PHASE, **(values or OVERLOAD))
    await hass.async_block_till_done()


async def wait(hass: HomeAssistant, seconds: int) -> None:
    """Let the time pass."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


def closings(gateway: FakeGateway) -> int:
    """Return how many times the breaker was closed, and check nothing unlocks."""
    sent = [value for _, key, value in gateway.written if key == "Ctrl"]
    assert 3 not in sent
    return sent.count(2)


async def test_disabled_by_default(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    entity_registry: er.EntityRegistry,
) -> None:
    """Nothing is closed unless the user asks for it."""
    assert hass.states.get(RECLOSE).state == "off"
    await trip(hass, gateway)
    await wait(hass, 600)
    assert closings(gateway) == 0
    # A breaker that cannot tell short circuits apart does not offer it.
    assert not entity_registry.async_get_entity_id(
        "switch", DOMAIN, f"{SINGLE_PHASE}_auto_reclose"
    )


async def test_three_attempts(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    issue_registry: ir.IssueRegistry,
) -> None:
    """The breaker is closed three times, and then the user is told."""
    await call(hass, "turn_on", RECLOSE)
    for attempt, delay in enumerate((30, 60, 180), start=1):
        await trip(hass, gateway)
        await wait(hass, delay - 2)
        assert closings(gateway) == attempt - 1
        await wait(hass, delay + 1)
        assert closings(gateway) == attempt
        assert hass.states.get(SWITCH).state == "on"

    await trip(hass, gateway)
    assert not issue_registry.async_get_issue(DOMAIN, ISSUE)
    await wait(hass, 31)
    await wait(hass, 600)
    assert closings(gateway) == 3
    issue = issue_registry.async_get_issue(DOMAIN, ISSUE)
    assert issue.translation_placeholders == {"name": "NB2 000109", "attempts": "3"}

    # Once the user closes it, it starts again.
    await call(hass, "turn_on", SWITCH)
    assert not issue_registry.async_get_issue(DOMAIN, ISSUE)
    await trip(hass, gateway)
    await wait(hass, 31)
    assert closings(gateway) == 5


@pytest.mark.parametrize(
    "values",
    [
        {"error": 3, "ChangeR": 11},  # Leakage
        {"error": 4, "ChangeR": 11},  # Leakage only in the record
        {"error": 3, "ChangeR": 6},  # Leakage only in the active fault
        {"error": 4, "ChangeR": 7},  # Short circuit
        {"error": 11, "ChangeR": 12},  # Test button
        {"error": 0, "ChangeR": 1},  # Opened by hand
        {"error": 4, "ChangeR": 2},  # Opened remotely
        {"error": 0, "ChangeR": 6},  # No active fault
        {"error": 5, "ChangeR": 6},  # Leakage, as real gateways send it
        {"error": 10, "ChangeR": 99},  # Not documented
        {"error": 4, "ChangeR": None},
        {"error": 4, "ChangeR": 6, "RemoteLock": 1},
        {"error": 4, "ChangeR": 6, "RemoteLock": None},
        {"error": 4, "ChangeR": 6, "model": 1},
    ],
)
async def test_not_allowed(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    values: dict[str, Any],
) -> None:
    """The breaker stays open if somebody has to check the circuit."""
    await call(hass, "turn_on", RECLOSE)
    await trip(hass, gateway, swStat=0, **values)
    await wait(hass, 31)
    await wait(hass, 600)
    assert closings(gateway) == 0


async def test_state_is_read_again(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """A lock set by others while waiting is respected."""
    await call(hass, "turn_on", RECLOSE)
    await trip(hass, gateway)
    gateway.breakers[THREE_PHASE]["RemoteLock"] = 1
    await wait(hass, 31)
    assert closings(gateway) == 0


@pytest.mark.parametrize("entity", [SWITCH, RECLOSE])
async def test_user_cancels(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    entity: str,
) -> None:
    """Turning off the breaker or the setting while waiting stops it."""
    await call(hass, "turn_on", RECLOSE)
    await trip(hass, gateway)
    await call(hass, "turn_off", entity)
    await wait(hass, 31)
    await wait(hass, 600)
    assert closings(gateway) == 0


async def test_opening_while_a_closing_waits(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """A closing that waits for its turn is not sent after the user opens."""
    await call(hass, "turn_on", RECLOSE)
    await trip(hass, gateway)
    coordinator = setup_entry.runtime_data
    send = coordinator.client.send_command

    async def slow(serial: str, command: int, **kwargs: Any) -> None:
        coordinator.reclosers[serial].pause()
        await send(serial, command, **kwargs)

    coordinator.client.send_command = slow
    await wait(hass, 31)
    assert closings(gateway) == 0


async def test_gateway_does_not_answer(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The attempt is not lost if the breaker cannot be read."""
    await call(hass, "turn_on", RECLOSE)
    await trip(hass, gateway)
    gateway.silent = True
    await wait(hass, 31)
    assert closings(gateway) == 0
    gateway.silent = False
    await wait(hass, 62)
    await wait(hass, 93)
    assert closings(gateway) == 1


@pytest.mark.parametrize("closed", [True, False])
async def test_restore(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    closed: bool,
) -> None:
    """The setting survives a restart, but nothing found open is closed."""
    mock_restore_cache(hass, [State(RECLOSE, "on")])
    if not closed:
        gateway.breakers[THREE_PHASE].update(OVERLOAD)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(RECLOSE).state == "on"
    await trip(hass, gateway)
    await wait(hass, 31)
    assert closings(gateway) == closed

    await trip(hass, gateway)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await wait(hass, 600)
    assert closings(gateway) == closed


def test_attempts_are_forgotten_when_stable() -> None:
    """The count starts again after ten minutes without trips."""
    breaker = Breaker(THREE_PHASE)
    breaker.set_lock(False)
    recloser = Recloser()

    def at(seconds: int, **values: Any) -> Step | None:
        breaker.apply(DeviceUpdate(THREE_PHASE, True, values))
        return recloser.next_step(breaker, START + timedelta(seconds=seconds))

    assert at(0, swStat=1) is None
    assert at(10, **OVERLOAD) is None
    assert at(39) is None
    assert at(40) is Step.RECLOSE
    at(50, swStat=1)
    at(639, swStat=1)
    assert recloser.attempts == 1
    at(640, swStat=1)
    assert recloser.attempts == 0
    # Closed, tripped and closed by hand within the period: they still count
    for start, delay in ((1000, 30), (1100, 60), (1200, 180), (1500, 30)):
        at(start - 1, swStat=1)
        assert at(start, **OVERLOAD) is None
        step = at(start + delay)
        assert step is (Step.GIVE_UP if start == 1500 else Step.RECLOSE)
    at(1600, swStat=1)
    assert at(1601, **OVERLOAD) is None
    assert recloser.due is None
