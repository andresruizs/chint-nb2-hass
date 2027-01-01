"""Tests for the entities."""

from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.chint_nb2.const import DOMAIN

from .fake_gateway import GATEWAY, SINGLE_PHASE, THREE_PHASE, FakeGateway

SWITCH = "switch.nb2_000009"
LOCK = "lock.nb2_000009_maintenance_lock"
TRIP = "event.nb2_000009_trip"


async def call(
    hass: HomeAssistant, domain: str, service: str, entity: str, **data: Any
) -> None:
    """Call an action."""
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity, **data}, blocking=True
    )


def commands(gateway: FakeGateway) -> list[tuple[str, int]]:
    """Return the control commands that were sent."""
    return [(serial, v) for serial, key, v in gateway.written if key == "Ctrl"]


@pytest.mark.parametrize(
    ("entity", "state"),
    [
        ("sensor.nb2_000009_voltage", "219.97"),
        ("sensor.nb2_000009_current", "4.996"),
        ("sensor.nb2_000009_power", "1099.2"),
        ("sensor.nb2_000009_energy", "3.185"),
        ("sensor.nb2_000009_frequency", "50.04"),
        ("sensor.nb2_000009_temperature", "27"),
        ("sensor.nb2_000009_active_fault", "none"),
        ("sensor.nb2_000009_last_event", "manual_opening"),
        ("sensor.nb2_000009_last_event_time", STATE_UNKNOWN),  # Clock never set
        ("sensor.nb2_000009_operations", "438"),
        ("sensor.nb2_000109_voltage_l2", "228.86"),
        ("sensor.nb2_000109_last_operation", "remote_closing"),
        ("sensor.nb2_000109_last_operation_time", "2026-12-01T09:00:00+00:00"),
        ("binary_sensor.nb2_000009_fault", "off"),
        ("binary_sensor.nb2_000009_manual_mode", "off"),
        (LOCK, "unlocked"),
    ],
)
async def test_states(
    hass: HomeAssistant, setup_entry: MockConfigEntry, entity: str, state: str
) -> None:
    """The values of the gateway are shown."""
    assert (current := hass.states.get(entity)), hass.states.async_entity_ids()
    assert current.state == state


async def test_unsupported_entities_are_not_created(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A single phase breaker has no entities for other phases."""
    keys = {
        entry.unique_id.removeprefix(f"{SINGLE_PHASE}_")
        for entry in er.async_entries_for_config_entry(
            entity_registry, setup_entry.entry_id
        )
        if entry.unique_id.startswith(SINGLE_PHASE)
    }
    assert "voltage_l1" in keys
    assert {"leakage_current", "leakage_trips"} <= keys
    assert not keys & {"voltage_l2", "power_l1", "last_change", "reactive_power"}


async def test_nb2le_leakage_sensors(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    entity_registry: er.EntityRegistry,
) -> None:
    """An NB2LE enables and reads its residual current entities."""
    current = "sensor.nb2_000009_leakage_current"
    trips = "sensor.nb2_000009_leakage_trips"
    assert hass.states.get(current).state == "0"
    assert hass.states.get(trips).state == "0"
    gateway.report(SINGLE_PHASE, Id=12.5, LeakLife=2)
    await hass.async_block_till_done()
    assert hass.states.get(current).state == "12.5"
    assert hass.states.get(trips).state == "2"
    assert not entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{THREE_PHASE}_leakage_current"
    )
    assert not entity_registry.async_get_entity_id(
        "sensor", DOMAIN, f"{THREE_PHASE}_leakage_trips"
    )


async def test_exported_power(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Exported power that arrives as unsigned is negative."""
    gateway.report(SINGLE_PHASE, Pt=(2**32 - 5000) / 10)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nb2_000009_power").state == "-500.0"


async def test_undocumented_code(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """An unknown fault is still a fault, and a missing value is unknown."""
    gateway.report(SINGLE_PHASE, error=99, Ua=None)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.nb2_000009_fault").state == "on"
    assert hass.states.get("sensor.nb2_000009_active_fault").state == STATE_UNKNOWN
    assert hass.states.get("sensor.nb2_000009_voltage").state == STATE_UNKNOWN


async def test_switch(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Opening and closing never send an unlock command."""
    await call(hass, "switch", "turn_off", SWITCH)
    assert hass.states.get(SWITCH).state == "off"
    await call(hass, "switch", "turn_on", SWITCH)
    assert hass.states.get(SWITCH).state == "on"
    assert commands(gateway) == [(SINGLE_PHASE, 1), (SINGLE_PHASE, 2)]


@pytest.mark.parametrize(
    ("values", "key"), [({"RemoteLock": 1}, "locked"), ({"model": 1}, "manual_mode")]
)
async def test_closing_is_refused(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    values: dict[str, int],
    key: str,
) -> None:
    """The state is read again, so a lock HA does not know of yet is respected."""
    gateway.breakers[SINGLE_PHASE].update(swStat=0, **values)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "switch", "turn_on", SWITCH)
    assert err.value.translation_key == key
    assert commands(gateway) == []


async def test_closing_is_refused_if_lock_is_unreadable(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """A breaker is not closed without knowing if it is locked."""
    gateway.breakers[SINGLE_PHASE]["RemoteLock"] = None
    with pytest.raises(ServiceValidationError):
        await call(hass, "switch", "turn_on", SWITCH)
    assert commands(gateway) == []


async def test_lock_without_rs485(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The lock that the gateway reports is not trusted, as it is always 0."""
    gateway.rs485 = False
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "switch", "turn_on", SWITCH)
    assert err.value.translation_key == "locked"
    assert hass.states.get(LOCK).state == STATE_UNKNOWN
    gateway.report(SINGLE_PHASE, RemoteLock=0)
    await hass.async_block_till_done()
    assert hass.states.get(LOCK).state == STATE_UNKNOWN
    await call(hass, "switch", "turn_off", SWITCH)
    assert commands(gateway) == [(SINGLE_PHASE, 1)]


@pytest.mark.parametrize(
    "answer",
    [
        None,
        5,
        "",
        "not hex",
        "64 83 02 00 40",  # Error
        "65 03 02 00 40",  # Another breaker
        "64 03 02 00",  # Cut
    ],
)
async def test_lock_with_invalid_answer(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway, answer: Any
) -> None:
    """Only a valid answer tells if the breaker is locked."""
    with (
        patch.object(gateway, "_modbus", return_value=answer),
        pytest.raises(ServiceValidationError) as err,
    ):
        await call(hass, "switch", "turn_on", SWITCH)
    assert err.value.translation_key == "locked"
    assert commands(gateway) == []


async def test_leakage_code(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Real gateways send an undocumented code for leakages."""
    gateway.report(SINGLE_PHASE, error=5)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nb2_000009_active_fault").state == "leakage"


@pytest.mark.parametrize(
    ("time_zone", "expected"),
    [
        ("UTC-3", "2026-12-01T13:00:00+00:00"),
        ("CST-8", "2026-12-01T02:00:00+00:00"),
        ("UTC+99", "2026-12-01T02:00:00+00:00"),
        (None, "2026-12-01T02:00:00+00:00"),  # The one from the factory, China
    ],
)
async def test_time_zone(
    hass: HomeAssistant,
    gateway: FakeGateway,
    config_entry: MockConfigEntry,
    time_zone: str | None,
    expected: str,
) -> None:
    """The breakers use the time zone of the gateway."""
    gateway.values["time_zone"] = time_zone
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.nb2_000109_last_operation_time")
    assert state.state == expected


async def test_command_errors(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """A command that is not carried out raises an error."""
    gateway.stuck = True
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "switch", "turn_off", SWITCH)
    assert err.value.translation_key == "not_confirmed"
    assert hass.states.get(SWITCH).state == "on"

    gateway.reject = True
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "switch", "turn_off", SWITCH)
    assert err.value.translation_key == "command_rejected"

    gateway.offline = {SINGLE_PHASE}
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "button", "press", "button.nb2_000009_identify")
    assert err.value.translation_key == "breaker_offline"

    gateway.silent = True
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "button", "press", "button.nb2_000109_identify")
    assert err.value.translation_key == "gateway_timeout"


async def test_lock(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Locking requires the breaker to be open."""
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "lock", "lock", LOCK)
    assert err.value.translation_key == "open_before_locking"
    assert commands(gateway) == []

    await call(hass, "switch", "turn_off", SWITCH)
    await call(hass, "lock", "lock", LOCK)
    assert hass.states.get(LOCK).state == "locked"
    await call(hass, "lock", "unlock", LOCK)
    assert hass.states.get(LOCK).state == "unlocked"
    assert [value for _, value in commands(gateway)] == [1, 5, 3]


async def test_trip(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Trips fire an event, and other operations do not."""
    assert hass.states.get(TRIP).state == STATE_UNKNOWN

    gateway.report(SINGLE_PHASE, EventR=5, EventT="2026-12-30 10:00:00")
    await hass.async_block_till_done()
    state = hass.states.get(TRIP)
    assert state.attributes["event_type"] == "leakage"

    gateway.report(SINGLE_PHASE, EventR=5, EventT="2026-12-30 10:00:00")
    gateway.report(SINGLE_PHASE, EventR=7, EventT="2026-12-30 11:00:00")
    gateway.report(SINGLE_PHASE, EventR=None, EventT=None)
    await hass.async_block_till_done()
    assert hass.states.get(TRIP) == state

    gateway.report(SINGLE_PHASE, EventR=99, EventT="2026-12-30 12:00:00")
    await hass.async_block_till_done()
    assert hass.states.get(TRIP).attributes["event_type"] == "unknown"


async def test_trip_values(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The event tells what the breaker measured when it tripped."""
    values = {"EUa": 229.5, "EUb": 230.1, "EIa": 61.2, "EId": 0, "ETemp": None}
    gateway.breakers[THREE_PHASE].update(values)
    gateway.breakers[SINGLE_PHASE].update(values)
    trip = {"EventR": 1, "EventT": "2026-12-30 10:00:00"}
    gateway.report(SINGLE_PHASE, **trip)
    gateway.report(THREE_PHASE, ChangeR=6, ChangeT="2026-12-30 10:00:00")
    await hass.async_block_till_done()

    def measured(entity: str) -> dict[str, Any]:
        attributes = hass.states.get(entity).attributes
        hidden = {"event_type", "event_types", "friendly_name"}
        return {k: v for k, v in attributes.items() if k not in hidden}

    assert measured(TRIP) == {"voltage": 229.5, "current": 61.2, "leakage_current": 0}
    assert measured("event.nb2_000109_trip") == {
        "voltage_l1": 229.5,
        "voltage_l2": 230.1,
        "current_l1": 61.2,
        "leakage_current": 0,
    }


async def test_trip_without_values(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The event is fired even if the measurements cannot be read."""
    gateway.silent = True
    gateway.report(SINGLE_PHASE, EventR=5, EventT="2026-12-30 10:00:00")
    await hass.async_block_till_done()
    attributes = hass.states.get(TRIP).attributes
    assert attributes["event_type"] == "leakage"
    assert "voltage" not in attributes


async def test_address(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    gateway: FakeGateway,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The address of the gateway is read from time to time."""
    sensor = "sensor.smg_000001_ip_address"
    assert hass.states.get(sensor).state == "192.168.1.60"
    gateway.values["cur_ip_addr"] = "192.168.1.61"
    freezer.tick(660)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(sensor).state == "192.168.1.61"


async def test_short_circuit(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """Newer breakers tell short circuits apart."""
    gateway.report(THREE_PHASE, swStat=0, ChangeR=7, ChangeT="2026-12-30 10:00:00")
    await hass.async_block_till_done()
    state = hass.states.get("event.nb2_000109_trip")
    assert state.attributes["event_type"] == "short_circuit"


async def test_buttons(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The buttons send their command."""
    gateway.written.clear()
    await call(hass, "button", "press", "button.nb2_000009_identify")
    await call(hass, "button", "press", "button.nb2_000009_synchronize_clock")
    await call(hass, "button", "press", "button.smg_000001_restart")
    await hass.async_block_till_done()
    assert gateway.written == [
        (SINGLE_PHASE, "Ctrl", 4),
        (SINGLE_PHASE, "CaliTime", 1),
        (GATEWAY, "reboot", 1),
    ]


@pytest.mark.usefixtures("enable_all_entities")
async def test_report_cycle(
    hass: HomeAssistant, setup_entry: MockConfigEntry, gateway: FakeGateway
) -> None:
    """The report interval can be changed."""
    entity = "number.smg_000001_report_interval"
    assert hass.states.get(entity).state == "1.0"
    await call(hass, "number", "set_value", entity, value=5)
    assert hass.states.get(entity).state == "5.0"
    assert gateway.written[-1] == (GATEWAY, "general_cycle", 5)


async def test_diagnostics(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """Diagnostics do not contain serial numbers."""
    from custom_components.chint_nb2.diagnostics import (  # noqa: PLC0415
        async_get_config_entry_diagnostics,
    )

    result = await async_get_config_entry_diagnostics(hass, setup_entry)
    assert len(result["breakers"]) == 2
    assert result["breakers"][0]["values"]["Ua"] == 219.97
    for secret in (GATEWAY, SINGLE_PHASE, THREE_PHASE, "84:FC:E6"):
        assert secret not in str(result)
    assert setup_entry.domain == DOMAIN
